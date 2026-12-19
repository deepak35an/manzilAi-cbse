"""
Import Class X students into Bengali Senior Secondary School.

Reads the school roster (S.NO. / STUDENT ID / STUDENT NAME), creates a
student account for each row, assigns phones starting at 9000000001, and
allocates the Class 10 CBSE test.

Safe to re-run. Rows whose student ID is already in the organization are
skipped.

Usage (from the backend directory):

    python -m scripts.import_bengali_class_x
    python -m scripts.import_bengali_class_x --dry-run

Docker:

    docker compose exec backend python -m scripts.import_bengali_class_x
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import re
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.models.organization import Organization
from app.models.student_credentials import StudentCredentials
from app.models.user import User, UserRole
from app.services.exam_access import validate_student_allocation
from app.utils.credentials import encrypt_password, generate_password, generate_username, hash_password
from app.utils.helpers import normalize_phone


ORG_NAME = "Bengali Senior Secondary School"
ALLOCATED_EXAM = "Class 10 CBSE"
CLASS_NAME = "10"
PHONE_START = 9000000001
IMPORT_TAG = "bengali_class_x"
DEFAULT_XLSX = Path(__file__).resolve().parent / "data" / "CLASS_X.xlsx"
DEFAULT_CREDENTIALS = Path(__file__).resolve().parent / "data" / "bengali_class_x_credentials.csv"

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = {"r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
PKG_REL_NS = {"pr": "http://schemas.openxmlformats.org/package/2006/relationships"}


def _col_index(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch.upper()) - 64)
    return index - 1


def _cell_value(cell: ET.Element, shared: list[str]) -> str:
    cell_type = cell.attrib.get("t")
    value_el = cell.find("m:v", NS)
    inline = cell.find("m:is", NS)
    if cell_type == "s" and value_el is not None and value_el.text is not None:
        return shared[int(value_el.text)]
    if cell_type == "inlineStr" and inline is not None:
        return "".join((node.text or "") for node in inline.findall(".//m:t", NS))
    if value_el is not None and value_el.text is not None:
        return value_el.text
    return ""


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    values: list[str] = []
    for item in root.findall("m:si", NS):
        values.append("".join((node.text or "") for node in item.findall(".//m:t", NS)))
    return values


def _sheet_paths(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {
        rel.attrib["Id"]: rel.attrib["Target"]
        for rel in rels.findall("pr:Relationship", PKG_REL_NS)
    }
    sheets: list[tuple[str, str]] = []
    for sheet in workbook.findall("m:sheets/m:sheet", NS):
        rel_id = sheet.attrib.get(f"{{{REL_NS['r']}}}id")
        target = targets.get(rel_id or "", "")
        if not target:
            continue
        path = target if target.startswith("xl/") else f"xl/{target.lstrip('/')}"
        sheets.append((sheet.attrib.get("name") or path, path))
    return sheets


def _sheet_rows(archive: zipfile.ZipFile, sheet_path: str, shared: list[str]) -> list[list[str]]:
    root = ET.fromstring(archive.read(sheet_path))
    rows: list[list[str]] = []
    for row in root.findall("m:sheetData/m:row", NS):
        cells: dict[int, str] = {}
        max_index = -1
        for cell in row.findall("m:c", NS):
            ref = cell.attrib.get("r") or ""
            index = _col_index(ref) if ref else max_index + 1
            cells[index] = _cell_value(cell, shared).strip()
            max_index = max(max_index, index)
        if max_index < 0:
            rows.append([])
            continue
        rows.append([cells.get(i, "") for i in range(max_index + 1)])
    return rows


def _batch_label(sheet_name: str, rows: list[list[str]]) -> str:
    for row in rows[:3]:
        text = " ".join(part for part in row if part).strip()
        match = re.search(r"BATCH\s*[-:]?\s*(\d+)", text, re.IGNORECASE)
        if match:
            return match.group(1)
    match = re.search(r"(\d+)", sheet_name)
    return match.group(1) if match else sheet_name


def _header_map(row: list[str]) -> dict[str, int] | None:
    labels = [re.sub(r"\s+", " ", cell).strip().lower() for cell in row]
    mapping: dict[str, int] = {}
    for index, label in enumerate(labels):
        if label in {"s.no.", "s.no", "sno", "sl.no.", "sl no"}:
            mapping["sno"] = index
        elif "student id" in label or label in {"id", "roll", "roll no", "roll no."}:
            mapping["student_id"] = index
        elif "student name" in label or label == "name":
            mapping["name"] = index
    if "student_id" in mapping and "name" in mapping:
        return mapping
    return None


def _title_name(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", value).strip()
    return " ".join(part.capitalize() for part in cleaned.split(" "))


def _split_name(full_name: str) -> tuple[str, str]:
    parts = _title_name(full_name).split(" ")
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def load_roster(xlsx_path: Path) -> list[dict]:
    if not xlsx_path.exists():
        raise SystemExit(f"Roster file not found: {xlsx_path}")

    students: list[dict] = []
    seen_ids: set[str] = set()
    with zipfile.ZipFile(xlsx_path) as archive:
        shared = _shared_strings(archive)
        for sheet_name, sheet_path in _sheet_paths(archive):
            rows = _sheet_rows(archive, sheet_path, shared)
            batch = _batch_label(sheet_name, rows)
            header = None
            for row in rows:
                if header is None:
                    header = _header_map(row)
                    continue
                student_id = row[header["student_id"]].strip() if header["student_id"] < len(row) else ""
                name = row[header["name"]].strip() if header["name"] < len(row) else ""
                if not student_id or not name:
                    continue
                if student_id in seen_ids:
                    print(f"Skipping duplicate student ID {student_id} ({name})")
                    continue
                seen_ids.add(student_id)
                first_name, last_name = _split_name(name)
                students.append(
                    {
                        "student_id": student_id,
                        "full_name": _title_name(name),
                        "first_name": first_name,
                        "last_name": last_name,
                        "batch": batch,
                    }
                )
    if not students:
        raise SystemExit(f"No students found in {xlsx_path}")
    return students


async def _resolve_org(session: AsyncSession, org_arg: str) -> Organization:
    stmt = select(Organization).where(
        or_(
            Organization.slug == org_arg,
            func.lower(Organization.name) == org_arg.lower(),
        )
    )
    org = (await session.execute(stmt)).scalar_one_or_none()
    if org is None:
        known = (await session.execute(select(Organization.name, Organization.slug))).all()
        lines = "\n".join(f"  - {name} (slug: {slug})" for name, slug in known) or "  (none)"
        raise SystemExit(f"No organization named '{org_arg}'.\nOrganizations:\n{lines}")
    return org


def _next_phone(taken: set[str], start: int) -> str:
    number = start
    while True:
        phone = normalize_phone(str(number))
        if len(phone) == 10 and phone not in taken:
            return phone
        number += 1


async def import_students(
    xlsx_path: Path,
    org_arg: str,
    phone_start: int,
    dry_run: bool,
    credentials_path: Path,
) -> None:
    roster = load_roster(xlsx_path)
    print(f"Loaded {len(roster)} students from {xlsx_path.name}")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    created_rows: list[dict] = []
    skipped = 0

    async with factory() as session:
        org = await _resolve_org(session, org_arg)
        validate_student_allocation(org, [ALLOCATED_EXAM])

        existing_students = (
            await session.execute(
                select(User).where(User.org_id == org.id, User.role == UserRole.student)
            )
        ).scalars().all()
        imported_ids = {
            str((student.metadata_ or {}).get("student_id"))
            for student in existing_students
            if (student.metadata_ or {}).get("student_id")
        }

        taken_phones = set((await session.execute(select(User.phone))).scalars().all())
        next_phone_number = phone_start

        print(f"Organization : {org.name}")
        print(f"Test         : {ALLOCATED_EXAM}")
        print(f"Class        : {CLASS_NAME}")
        if dry_run:
            print("Mode         : dry run (no database writes)")

        for entry in roster:
            if entry["student_id"] in imported_ids:
                skipped += 1
                continue

            phone = _next_phone(taken_phones, next_phone_number)
            next_phone_number = int(phone) + 1
            taken_phones.add(phone)

            username = ""
            password = ""
            if not dry_run:
                student = User(
                    id=uuid.uuid4(),
                    phone=phone,
                    first_name=entry["first_name"],
                    last_name=entry["last_name"],
                    email=None,
                    role=UserRole.student,
                    org_id=org.id,
                    metadata_={
                        "class": CLASS_NAME,
                        "batch": entry["batch"],
                        "student_id": entry["student_id"],
                        "allocated_exams": [ALLOCATED_EXAM],
                        "import_source": IMPORT_TAG,
                    },
                )
                session.add(student)
                await session.flush()

                username = await generate_username(
                    entry["first_name"], entry["last_name"], phone, session
                )
                password = generate_password()
                session.add(
                    StudentCredentials(
                        id=uuid.uuid4(),
                        user_id=student.id,
                        username=username,
                        hashed_password=hash_password(password),
                        encrypted_password=encrypt_password(password),
                    )
                )
                await session.flush()

            created_rows.append(
                {
                    "phone": phone,
                    "student_id": entry["student_id"],
                    "name": entry["full_name"],
                    "first_name": entry["first_name"],
                    "last_name": entry["last_name"],
                    "batch": entry["batch"],
                    "class": CLASS_NAME,
                    "allocated_exam": ALLOCATED_EXAM,
                    "username": username,
                    "password": password,
                }
            )

        if dry_run:
            await session.rollback()
        else:
            await session.commit()

    await engine.dispose()

    if created_rows and not dry_run:
        credentials_path.parent.mkdir(parents=True, exist_ok=True)
        with credentials_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "phone",
                    "student_id",
                    "name",
                    "batch",
                    "class",
                    "allocated_exam",
                    "username",
                    "password",
                ],
            )
            writer.writeheader()
            for row in created_rows:
                writer.writerow({key: row[key] for key in writer.fieldnames})

    print()
    print(f"Created      : {len(created_rows)}")
    print(f"Skipped      : {skipped} already imported")
    if created_rows:
        print(f"Phones       : {created_rows[0]['phone']} – {created_rows[-1]['phone']}")
        print("Sample:")
        for row in created_rows[:5]:
            login = f"  {row['username']} / {row['password']}" if row["username"] else ""
            print(f"  {row['phone']}  {row['name']}  (ID {row['student_id']}, batch {row['batch']}){login}")
    if created_rows and not dry_run:
        print(f"Credentials  : {credentials_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Add Class X students to Bengali Senior Secondary School."
    )
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX, help="Path to CLASS X.xlsx")
    parser.add_argument("--org", default=ORG_NAME, help="Organization name or slug")
    parser.add_argument("--phone-start", type=int, default=PHONE_START, help="First 10-digit phone number")
    parser.add_argument("--credentials", type=Path, default=DEFAULT_CREDENTIALS, help="CSV path for generated logins")
    parser.add_argument("--dry-run", action="store_true", help="Parse the roster and print the plan without writing")
    args = parser.parse_args()
    if len(str(args.phone_start)) != 10:
        raise SystemExit("--phone-start must be a 10-digit number")
    asyncio.run(
        import_students(
            xlsx_path=args.xlsx,
            org_arg=args.org,
            phone_start=args.phone_start,
            dry_run=args.dry_run,
            credentials_path=args.credentials,
        )
    )


if __name__ == "__main__":
    main()

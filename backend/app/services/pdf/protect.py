from pathlib import Path

import pikepdf

from app.utils.files import validate_pdf_file


def protect_pdf(
    input_path: Path,
    output_path: Path,
    *,
    user_password: str,
    owner_password: str | None = None,
    allow_print: bool = True,
    allow_copy: bool = False,
) -> int:
    if not user_password or len(user_password) < 4:
        raise ValueError("PDF password must be at least 4 characters")

    page_count = validate_pdf_file(input_path)
    perms = pikepdf.Permissions(
        extract=allow_copy,
        print_highres=allow_print,
        print_lowres=allow_print,
        modify_annotation=False,
        modify_assembly=False,
        modify_form=False,
        modify_other=False,
    )
    encryption = pikepdf.Encryption(
        user=user_password,
        owner=owner_password or user_password,
        R=6,
        allow=perms,
    )

    with pikepdf.open(str(input_path)) as pdf:
        pdf.save(str(output_path), encryption=encryption)
    return page_count


def unlock_pdf(input_path: Path, output_path: Path, *, password: str) -> int:
    validate_pdf_file(input_path, allow_encrypted=True)
    try:
        with pikepdf.open(str(input_path), password=password) as pdf:
            page_count = len(pdf.pages)
            pdf.save(str(output_path))
            return page_count
    except pikepdf.PasswordError as exc:
        raise ValueError("Incorrect PDF password") from exc

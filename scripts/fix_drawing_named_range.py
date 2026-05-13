"""Fix МЕСТО_ЧЕРТЕЖА named range in Excel calculator templates."""
import os
import xlwings as xw

PLACEHOLDER_TEXT = "место для чертежа"

TEMPLATES = [
    "calculators/Калькуляция_балконные_ограждения_для застекленных лоджий+ЧМ+_КП_новое 2026.xlsx",
    "calculators/Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx",
]


def fix_named_range(path: str) -> None:
    print(f"--- {os.path.basename(path)} ---")
    app = xw.App(visible=False)
    try:
        wb = app.books.open(os.path.abspath(path))
        sheet = wb.sheets["КП"]
        ur = sheet.used_range
        found_cell = None
        for row in range(1, int(ur.last_cell.row) + 1):
            for col in range(1, int(ur.last_cell.column) + 1):
                v = sheet.range((row, col)).value
                if isinstance(v, str) and PLACEHOLDER_TEXT in v.lower():
                    found_cell = sheet.range((row, col))
                    break
            if found_cell:
                break

        if found_cell is None:
            print("  WARNING: placeholder text not found — skipping")
            wb.api.Close(SaveChanges=False)
            return

        anchor = getattr(found_cell, "merge_area", found_cell)
        print(
            f"  Found placeholder at {found_cell.address}: "
            f"merge_area={anchor.address} "
            f"top={anchor.top:.1f} left={anchor.left:.1f} "
            f"w={anchor.width:.1f} h={anchor.height:.1f}"
        )

        # Remove stale named range if it exists
        try:
            wb.api.Names("МЕСТО_ЧЕРТЕЖА").Delete()
            print("  Deleted stale МЕСТО_ЧЕРТЕЖА named range")
        except Exception:
            pass

        # Create clean named range pointing to the merge area
        anchor.name = "МЕСТО_ЧЕРТЕЖА"

        # Verify
        verified = sheet.range("МЕСТО_ЧЕРТЕЖА")
        print(
            f"  Set МЕСТО_ЧЕРТЕЖА -> {verified.address} "
            f"top={verified.top:.1f} left={verified.left:.1f} "
            f"w={verified.width:.1f} h={verified.height:.1f}"
        )

        wb.save()
        wb.api.Close(SaveChanges=False)
        print("  Saved OK")
    except Exception as exc:
        import traceback
        print(f"  ERROR: {exc}")
        traceback.print_exc()
        try:
            wb.api.Close(SaveChanges=False)
        except Exception:
            pass
    finally:
        app.quit()


if __name__ == "__main__":
    for template in TEMPLATES:
        fix_named_range(template)

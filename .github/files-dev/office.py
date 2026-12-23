"""What LibreOffice shows beside what our reader gives."""
import importlib.util, json, shutil, subprocess, sys, unittest
from pathlib import Path
pandoc, out = sys.argv[1], Path(sys.argv[2])
sys.argv[1:] = [pandoc]
spec = importlib.util.spec_from_file_location("ours", "cloud/team/test/word_numbers.py")
ours = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ours)
import read
from count import count, plain, shown
read.PROGRAMS = pandoc
made = out / "made"
made.mkdir(parents=True)
subprocess.run([sys.executable, "cloud/team/test/contracts.py", out / "contracts"], check=True, stdout=subprocess.DEVNULL)
real, given = ours.text, {}
def keep(file):
    answer = real(file)
    if not isinstance(file, Path) and len(answer) < 5000:
        test = next(frame for frame in names())
        name = f"{len(given):03} {test}"
        file.seek(0)
        with open(made / f"{name}.docx", "wb") as copy:
            shutil.copyfileobj(file, copy)
        given[name] = answer
    return answer
def names():
    frame = sys._getframe(2)
    while frame:
        if frame.f_code.co_name.startswith("test_"):
            yield frame.f_code.co_name
        frame = frame.f_back
ours.text = keep
import zipfile
def whole(path):
    """LibreOffice wants the list of parts."""
    with zipfile.ZipFile(path, "a") as book:
        if "[Content_Types].xml" not in book.namelist():
            kind = "application/vnd.openxmlformats-officedocument.wordprocessingml."
            book.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>' + "".join(f'<Override PartName="/word/{part}.xml" ContentType="{kind}{name}+xml"/>' for part, name in (("document", "document.main"), ("numbering", "numbering"), ("styles", "styles"))) + "</Types>")
unittest.main(ours, argv=["x"], exit=False)
ours.text = real
def plainly(path):
    return real(path)
for name in ("cn-1-labels-word365", "numbering-linked-level-other-style", "numbering-shared-abstract-styles", "numbering-stories", "numbering-unlinked-level-claim"):
    shutil.copy(f"cloud/team/test/word-numbers/{name}.docx", made)
    given[name] = plainly(made / f"{name}.docx")
for kind, legal in (("legal over 01", "<w:isLgl/>"), ("no legal over 01", "")):
    file = ours.word(ours.p("x", 1) + ours.p("y", 1, 1), ours.rules(ours.level(0, form="decimalZero") + ours.level(1, more=legal)))
    with open(made / f"{kind}.docx", "wb") as copy:
        file.seek(0); shutil.copyfileobj(file, copy)
    given[kind] = plainly(made / f"{kind}.docx")
for form in ("russianLower", "russianUpper", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman", "decimalZero"):
    file = ours.word(ours.p("x", 1) * 60, ours.rules(ours.level(0, "%1)", form)))
    with open(made / f"{form}.docx", "wb") as copy:
        file.seek(0); shutil.copyfileobj(file, copy)
    given[form] = plainly(made / f"{form}.docx")
def office(form, source, target):
    subprocess.run(["soffice", "--headless", "--convert-to", form, "--outdir", target, *source], check=True, stdout=subprocess.DEVNULL)
for path in made.glob("*.docx"): whole(path)
office("txt:Text (encoded):UTF8", sorted(made.glob("*.docx")), out / "made-txt")
office("txt:Text (encoded):UTF8", sorted((out / "contracts").glob("*.docx")), out / "contracts-txt")
office("pdf", sorted((out / "contracts").glob("*.docx")), out / "contracts-pdf")
for name, want in json.loads((out / "contracts/numbers.json").read_text()).items():
    stem = Path(name).stem
    pdf = subprocess.check_output(["pdftotext", "-layout", out / "contracts-pdf" / f"{stem}.pdf", "-"], text=True)
    print("contract", name, len(want["clauses"]), "numbers; other in the PDF:", count(pdf, want["clauses"]))
def flat(text):
    return [line for line in (" ".join(plain(line.lstrip("# ")).split()) for line in text.split("\n")) if line]
same = 0
for name, answer in given.items():
    target = out / "made-txt" / f"{name}.txt"
    theirs = flat(target.read_text("utf-8-sig")) if target.exists() else ["(no file)"]
    if theirs == flat(answer):
        same += 1
        continue
    print("\n==", name)
    a, b = flat(answer), theirs
    import difflib
    print("\n".join(line for line in difflib.unified_diff(a, b, "ours", "LibreOffice", lineterm="", n=0)))
print("\nthe same:", same, "of", len(given))

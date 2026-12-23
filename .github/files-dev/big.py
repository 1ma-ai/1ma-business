import importlib.util, shutil, sys
sys.path.insert(0, "cloud/team/test")
spec = importlib.util.spec_from_file_location("ours", "cloud/team/test/word_numbers.py")
ours = importlib.util.module_from_spec(spec); 
folder = sys.argv[1]; sys.argv[1:] = ["x"]
spec.loader.exec_module(ours)
rules = ours.rules(ours.level(0) + ours.level(1) + ours.level(2))
def save(name, body):
    file = ours.word(body, rules); file.seek(0)
    with open(f"{folder}/{name}.docx", "wb") as copy: shutil.copyfileobj(file, copy)
t = "The supplier delivers the goods in parts on the agreed days. " * 2
save("12000 numbered", "".join(ours.p(t + str(i), 1, (0, 1, 2, 2, 1)[i % 5]) for i in range(12000)))
save("12000 plain", "".join(ours.p(t + str(i)) for i in range(12000)))
save("20000 rows of 3 numbered", "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{ours.p(f'cell {i}', 1, 1)}</w:tc>" for _ in range(3)) + "</w:tr>" for i in range(20000)) + "</w:tbl>" + ours.p("end"))
save("20000 rows of 6 plain", "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{ours.p(f'cell {i}')}</w:tc>" for _ in range(6)) + "</w:tr>" for i in range(20000)) + "</w:tbl>" + ours.p("end"))

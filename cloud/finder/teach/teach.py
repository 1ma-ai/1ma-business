"""One pilot language per training job. The comparison uses the unmodified scorer on our own sample."""

import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import finder
import score
from places import final, join
from view import View

SEED = 271
KINDS = ("PERSON", "ADDRESS", "BIRTH_DATE", "DOC", "BANK", "PHONE", "EMAIL")
LABELS = ["O", *(prefix + k for k in KINDS for prefix in ("B-", "I-"))]


def fill(body, changes):
    text, pos, marks = "", 0, {}
    rows = {name: [] for name in score.LISTS}
    for m in score.MARK.finditer(body):
        name, optional, old = m.groups()
        kind, _, group = name.partition("_")
        value = changes.get((name, old), old)
        if optional or not value.strip() or kind not in {"STAY", "DOB", *KINDS}:
            raise ValueError(name)
        text += body[pos:m.start()]
        at = len(text), len(text) + len(value)
        text, pos = text + value, m.end()
        if kind != "STAY":
            marks[at] = kind, False
        key = next((n for n, types in score.LISTS.items() if kind in types), "stay")
        rows[key].append(dict(at=at, value=value, kind=group, counts="O" if group == "ORD" else "N", format=group or kind))
    text += body[pos:]
    assert all(text[slice(*r["at"])] == r["value"] for group in rows.values() for r in group)
    if "{{" in text or "}}" in text or (not changes and score.MARK.sub(r"\3", body) != text):
        raise ValueError("unbalanced marks")
    return dict(text=text, marks=marks, **rows)


def is_list(text):
    return len(text.splitlines()) >= 3 or text.count("|") >= 2 or text.count("\t") >= 2


def cells(data):
    groups = {(lo, form): [] for lo in (0, 60, 150, 350, 700) if lo <= finder.WINDOW for form in (False, True)}
    for x in data:
        key = max(lo for lo, _ in groups if lo <= len(x["text"])), x.get("listed") or is_list(x["text"])
        groups[key].append(x)
    return groups


def guard(lang, data):
    used = Counter(i for x in data for i in x.get("sources", ()))
    print(lang, "max uses", max(used.values(), default=0), "from/list/total/one/2-4/5+/names/addresses/sources")
    valid = True
    for (lo, table), rows in cells(data).items():
        n = Counter(min(5, len(x["marks"])) for x in rows)
        density = n[1], n[2]+n[3]+n[4], n[5]
        unique = [len({r["value"] for x in rows for r in x[k]}) for k in ("labels", "addresses")]
        print(lang, lo, int(table), len(rows), *density, *unique, len({i for x in rows for i in x.get("sources", ())}))
        valid &= 0 < 0.4*len(rows) <= sum(density) <= 0.7*len(rows) and (lo < 350 or all(density))
    assert valid, "unbalanced training texts"


def samples(bodies, check, draws=1, pools=None, rng=None):
    rng = rng or random.Random(SEED)
    reserved = {r["value"] for item in check for key in score.LISTS for r in item[key]}
    data = []
    for body in bodies:
        slots = {(m[1], m[3]): rng.sample(pools[m[1]], draws) for m in score.MARK.finditer(body)} if pools else {}
        for i in range(draws):
            marked = score.MARK.sub(lambda m: "{{"+m[1]+":"+slots[m[1], m[3]][i]+"}}", body) if slots else body
            item = fill(marked, {})
            if any(r["value"] in reserved for k in score.LISTS for r in item[k]):
                raise ValueError("check value in training")
            data.append(dict(item, body=marked))
    return data


def table(lang, rng, bank, goal, count, sources):
    labels = ("ФИО Адрес Телефон Почта Родился Документ Счёт Поле" if lang == "ru" else
              "Name Address Phone Email DOB Document Account Field").split()
    keys = ("PERSON_ORD", "ADDRESS", "PHONE", "EMAIL", "DOB", "DOC", "BANK", "STAY")
    sep, end, prefix = rng.choice([(" ", "\n", "{}. "), (" ", "\n", "- "), (" — ", "\n", ""),
                                   (",", "\n", ""), ("\t", "\n", ""), ("|", "\n", ""), (" | ", "\n", "| "),
                                   (" ", ", ", ""), ("\n", "\n\n", "")])
    cols = rng.choices((0, 0, 1, 1, 2, 3, 4, 5, 6, 7), k=rng.randint(1, min(5, 1 + goal//110)))
    split = cols[0] < 2 and rng.random() < .5 and sep != "\n"
    cols = cols[:1] if split else cols
    headings = ("Имя Фамилия", "Улица Дом Квартира") if lang == "ru" else ("First Last", "Street House Flat")
    head = headings[cols[0]].split() if split else [labels[c] for c in cols]
    rows = rng.randint(3, min(25, max(3, goal//(12*len(head)))))
    titled = rng.randrange(2) and sep != "\n"
    lines = [sep.join(head)] + ([sep.join(["---"]*len(head))] if sep == " | " else []) if titled else []
    active = rng.sample(range(rows*len(cols)), min(count, rows*len(cols)))
    drawn = {}
    for i in range(rows):
        fields = []
        for j, c in enumerate(cols):
            k = keys[c] if i*len(cols)+j in active else "STAY"
            if k == "STAY" and c != 7 and (titled or sep == "\n" or split or rng.randrange(4) == 0):
                fields.extend(["—"]*(len(head) if split else 1))
                continue
            pool = bank[k, split]
            if not drawn.get(k):
                drawn[k] = rng.sample(pool, min(len(pool), rows*len(cols)))
            source, parts = drawn[k].pop()
            sources.append(source)
            parts = ['"'+v.replace('"','""')+'"' if sep in (",","|"," | ") and (sep.strip() in v or '"' in v) else v for v in parts]
            parts = [sep.join(parts)] if k == "ADDRESS" else parts
            cue = labels[c]+": " if sep == "\n" or (not titled and c in (4, 5, 6) and k != "STAY") else ""
            fields.extend(cue + re.sub(r'^("?)(.+?)("?)$', r'\1{{'+k+r':\2}}\3', v) for v in parts)
        lines.append(prefix.format(i+1) + sep.join(fields))
    return end.join(lines)


def stock(lang, bodies, pools, reserved, size):
    rng, parts, bank = random.Random(SEED), defaultdict(list), defaultdict(list)
    for i, body in enumerate(bodies):
        for m in score.MARK.finditer(body):
            key, v = "PERSON_ORD" if m[1] in ("PERSON", "PERSON_ORD") else m[1].split("_")[0], m[3]
            if m[1].startswith("STAY_"):
                continue
            pools.setdefault(m[1], []).append(v)
            if "\n" in v or "\\n" in v or key == "PERSON":
                continue
            bank[key, False].append((i, (v,)))
            if key == "PERSON_ORD" and len(v.split()) == 2 and reserved.isdisjoint(v.casefold().split()):
                bank[key, True].append((i, v.split()))
            if key == "ADDRESS" and (match := re.fullmatch(r"(.+?)[ ,]+(\d+\w*)[-/ ,]+(\d{1,4})", v)):
                bank[key, True].append((i, match.groups()))
            if key == "ADDRESS" and (match := re.fullmatch(r"(\d+\w*) (.+?) (?:unit|flat|apt) (\w+)", v, re.I)):
                bank[key, True].append((i, (match[2], match[1], match[3])))
        pieces = [body]
        if not re.search(r'[|\t"]|\\n|\{\{(?:DOB|DOC|BANK)', body):
            pieces += re.split(r"(?<=\w\w\w[.!?])\s+(?=[А-ЯЁA-Z])|(?<=\}\}[.!?])\s+|(?<=[!?])\n", body)
        for piece in dict.fromkeys(pieces):
            bare = score.MARK.sub("", piece)
            if "{{" not in bare and "}}" not in bare:
                parts[sum(not m[1].startswith("STAY") for m in score.MARK.finditer(piece))].append((i, piece))
    bank["STAY", False].extend((None, (v,)) for k in sorted(pools) if k.startswith("STAY_") for v in pools[k])
    parts[0].extend((i, "{{STAY:"+v+"}}") for i, (v,) in bank["STAY", False] if i is not None)
    data, seen = [], {score.MARK.sub(r"\3", s) for s in bodies if "{{STAY:" in s}
    for i in range(size):
        goal = round(20*(finder.WINDOW/20)**(i/size))
        listed, positive = i%2, i//2%2
        for _ in range(500):
            sources, chunks, length = [], [], 0
            count = rng.choice((1, rng.randint(2, 4), rng.randint(5, 25))) if positive else 0
            if listed:
                chunks.append(table(lang, rng, bank, goal, count, sources))
                block = fill(chunks[0], {})
                length, count = len(block["text"]), max(0, count-len(block["marks"]))
            while length < goal - min(goal//10, 50):
                n = rng.choice([n for n in parts if n and n <= count] or [0]) if count else 0
                source, body = rng.choice(parts[n])
                sources.append(source)
                part, = samples([body], [], pools=pools, rng=rng)
                chunks.append(part["body"])
                length += len(part["text"])+1
                count -= n
            rng.shuffle(chunks)
            joiner = rng.choice((" ", "\n", "\n\n")) if listed or len(chunks) < 3 else " "
            item = fill(joiner.join(chunks), {})
            text = item["text"]
            if not max(20, goal-60) <= len(text) <= min(finder.WINDOW, goal+max(24, goal//5)):
                continue
            if not sources or text in seen or bool(item["marks"]) != positive or not listed and is_list(text):
                continue
            if re.search(r"\b[A-ZА-ЯЁ]\}\}\. +\{\{PERSON", joiner.join(chunks)) or any(
                    r["value"].casefold() in reserved for k in score.LISTS for r in item[k]):
                continue
            seen.add(text)
            data.append(dict(item, listed=listed, sources=[s for s in sources if s is not None]))
            break
        else:
            raise ValueError(goal)
    return data


def read(lang, extra=False):
    path = HERE / lang
    def records(pattern):
        return [s for f in sorted(path.glob(pattern)) for s in f.read_text().strip().split("\n\n")]
    check = [dict(fill(s, {}), kind=f.stem.split("-")[1]) for f in sorted(path.glob("check*"))
             for s in f.read_text().strip().split("\n\n")]
    bodies = records("check*") if extra else [s for p in ("[0-9]*", "clean*", "mix*", "pair*", "long*") for s in records(p)]
    pools = {} if extra else {p.stem: p.read_text().splitlines() for p in path.glob("STAY_*.txt")}
    held = [m for f in HERE.glob("*/check*") for m in score.MARK.finditer(f.read_text())]
    reserved = {m[3].casefold() for m in held}
    assert all(len(set(v)) == len(v) >= 60 and reserved.isdisjoint(x.casefold() for x in v) for v in pools.values())
    reserved.update(part.casefold() for m in held if m[1] == "PERSON_ORD" for part in m[3].split())
    data = stock(lang, bodies, pools, set() if extra else reserved, 400 if extra else 3600)
    if not extra:
        guard(lang, data)
    if len(set(x["text"] for x in data + check)) != len(data + check):
        raise ValueError("duplicate")
    return data, [dict(item, lang=lang, id=i) for i, item in enumerate(check)]


def aligned(item, tokenizer, spec):
    view = View(item["text"])
    start = view.start or range(len(view.rows) + 1)
    first, last = tokenizer.encode("").ids
    room, shared = spec["tokens"] - 2, spec["shared_tokens"]
    spans = []
    for left, right in finder.windows(view.rows):
        text = view.rows[left:right]
        encoded = tokenizer.encode(text, add_special_tokens=False)
        previous, tags, tokens = None, [], []
        for a, b in encoded.offsets:
            while a < b and text[a].isspace():
                a += 1
            if a == b:
                tags.append(-100)
                continue
            hits = [at for at in item["marks"] if start[left+a] < at[1] and start[left+b] > at[0]]
            tag = "O"
            if hits:
                at, = hits
                kind = item["marks"][at][0]
                tag = ("I-" if previous == at else "B-") + ("BIRTH_DATE" if kind == "DOB" else kind)
                previous = at
            tags.append(LABELS.index(tag))
            tokens.append((a, b, tag))
        spans.extend((left+a, left+b, k) for a, b, k in join(text, tokens))
        for i in range(0, max(len(tags) - shared, 1), room - shared):
            ids = [first, *encoded.ids[i:i+room], last]
            yield dict(input_ids=ids, attention_mask=[1]*len(ids), labels=[-100, *tags[i:i+room], -100])
    covered = {p for a, b, _ in final(view, spans, []) for p in range(start[a], start[b])}
    letters = {start[i] for i, c in enumerate(view.rows) if c.isalnum()}
    for a, b in item["marks"]:
        assert letters.intersection(range(a, b)) <= covered
    assert all(covered.isdisjoint(range(*r["at"])) for r in item["stay"])


def train(lang, smoke, output, state, deadline):
    import numpy as np
    import torch
    from tokenizers import Tokenizer
    from transformers import (AutoModelForTokenClassification, DataCollatorForTokenClassification,
                              PreTrainedTokenizerFast, Trainer, TrainerCallback, TrainingArguments, set_seed)
    from transformers.trainer_utils import get_last_checkpoint
    import build
    from models import Model

    if lang == "big":
        spec = dict(build.MODELS["ru"], repository="Tamarillo/pii-secrets-guard-base",
                    revision="2bac21ff0575710d7ffc570a7f33f85018a0990d", source={
                        "model.safetensors": "e10cebe74f55b4ee2a490981223bea219ca938b52f6b1d64aebadf4389a980fc",
                        "config.json": "67ee809df17d9e99b49063882facae5dc6a052cfdfafbf69d64041e61e1bb6f2",
                        "tokenizer.json": "992d4f4bd7d886d3c195679bad91c2bf8fa769271b73171a2e40b223eb0e6590"})
    else:
        spec = build.MODELS[lang]
    if lang == "en":
        spec["source"].pop("onnx/model.onnx")
        spec["source"]["model.safetensors"] = "026ba83dfd0a7f656d92451fd19d3ce5dcc2c0b27f21fb72c23e4c3f6b37766e"
    source = Path("source")
    source.mkdir(exist_ok=True)
    build.fetch(spec, source)
    tokenizer = Tokenizer.from_file(str(source / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.no_truncation()
    data = read("ru")[0] + read("en")[0] if lang == "big" else read(lang)[0]
    if smoke and lang != "big":
        for language in ("ru", "en"):
            for item in read(language)[0]:
                list(aligned(item, tokenizer, spec))
    rows = [row for item in data for row in aligned(item, tokenizer, spec)]
    print(lang, len(data), "texts", len(rows), "sequences", flush=True)
    set_seed(SEED)
    net, info = AutoModelForTokenClassification.from_pretrained(
        source, use_safetensors=True, attn_implementation="eager", ignore_mismatched_sizes=True, output_loading_info=True,
        id2label=dict(enumerate(LABELS)), label2id={name: i for i, name in enumerate(LABELS)})
    assert not info["unexpected_keys"] and all("classifier" in str(k) for k in (*info["missing_keys"], *info["mismatched_keys"]))
    fast = PreTrainedTokenizerFast(tokenizer_object=tokenizer, pad_token=tokenizer.id_to_token(net.config.pad_token_id))
    args = TrainingArguments(output_dir=state, use_cpu=True, per_device_train_batch_size=4, num_train_epochs=3,
                             max_steps=3 if smoke else -1, seed=SEED, learning_rate=2e-5, report_to="none",
                             save_strategy="no", disable_tqdm=True, logging_strategy="no")

    class Stop(TrainerCallback):
        def on_step_begin(self, args, state, control, **kwargs):
            self.start = time.monotonic()

        def on_step_end(self, args, state, control, **kwargs):
            if state.global_step == 2:
                print("step seconds", time.monotonic() - self.start, flush=True)
            if (smoke and state.global_step == 2) or time.time() >= deadline:
                control.should_save = control.should_training_stop = True

    for part in range(2 if smoke else 1):
        previous = get_last_checkpoint(state) if Path(state).exists() else None
        if smoke:
            assert bool(previous) == bool(part)
        trainer = Trainer(model=net, args=args, train_dataset=rows, callbacks=[Stop],
                          data_collator=DataCollatorForTokenClassification(fast))
        trainer.train(resume_from_checkpoint=previous)
        print("steps", trainer.state.global_step, trainer.state.max_steps, flush=True)
        if smoke:
            assert trainer.state.global_step == (3 if previous else 2)
    if trainer.state.global_step < trainer.state.max_steps:
        return
    del trainer
    net.eval().save_pretrained(source)
    build.export(source)
    target = Path(output) / lang
    target.mkdir(parents=True)
    build.quantize(source / "model.onnx", target)
    for name in ("config.json", "tokenizer.json", *(n for n in spec["source"] if n in ("LICENSE", "NOTICE"))):
        (target / name).write_bytes((source / name).read_bytes())
    for file in sorted(target.iterdir()):
        print(lang, file.name, build.digest(file))
    small = Model(target, spec)
    if smoke:
        import onnxruntime as ort
        session = ort.InferenceSession(str(source / "model.onnx"), providers=["CPUExecutionProvider"])
        for n in (17, 512):
            ids = torch.arange(n)[None]
            feed = {"input_ids": ids, "attention_mask": torch.ones_like(ids), "token_type_ids": torch.zeros_like(ids)}
            values = {i.name: feed[i.name] for i in session.get_inputs()}
            with torch.no_grad():
                logits = net(**values).logits.numpy()
            actual = session.run(None, {k: v.numpy() for k, v in values.items()})[0]
            np.testing.assert_allclose(actual, logits, atol=1e-4, rtol=1e-4)
            assert np.isfinite(small._read(ids[0, 1:-1].tolist())).all()


def count(directory):
    with score.Finder(directory) as service:
        for lang in ("ru", "en"):
            extra, check = read(lang, extra=True)
            places = [service.find(x["text"]) for x in check]
            result, misses = score.count(check, places)
            size = sum(len(x["text"]) for x in check)
            print(lang, "characters", size, "wrong/70k", result.get("wrong", 0)*70000/size, result)
            names = [row for item in check for row in item["labels"]]
            print("ordinary", sum(row["counts"] == "O" for row in names), "hard", sum(row["counts"] == "N" for row in names))
            for key in ("addresses", "numbers", "stay"):
                print(key, sum(len(x[key]) for x in check))
            partial = 0
            failures = Counter()
            for item, found in zip(check, places):
                covered = {p for a, b in found for p in range(a, b)}
                partial += sum(not covered.issuperset(range(*r["at"])) for r in item["addresses"])
            for what, _, i, _ in misses:
                failures[check[i]["kind"], what] += 1
            print("addresses with any visible character", partial, "misses by setting", failures)
            for cell, items in cells(extra).items():
                batch = [dict(x, lang=lang, id=i) for i, x in enumerate(items)]
                result, _ = score.count(batch, [service.find(x["text"]) for x in batch])
                totals = {k: sum(len(x[k]) for x in batch) for k in score.LISTS}
                print(lang, cell, len(batch), totals, result)


if __name__ == "__main__":
    if sys.argv[1] == "count":
        count(sys.argv[2])
    else:
        train(sys.argv[1], sys.argv[2] == "smoke", sys.argv[3], sys.argv[4], int(sys.argv[5]))

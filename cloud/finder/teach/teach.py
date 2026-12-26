"""One pilot language per training job. The comparison uses the unmodified scorer on our own sample."""

import random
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
        table = x.get("listed", False) or is_list(x["text"])
        groups[max(lo for lo, _ in groups if lo <= len(x["text"])), table].append(x)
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
    if not valid:
        raise ValueError("unbalanced training texts")


def samples(bodies, check, draws=5, pools=None):
    groups = defaultdict(dict)
    reserved = {r["value"] for item in check for key in score.LISTS for r in item[key]}
    for body in bodies:
        for m in score.MARK.finditer(body):
            if m[1].startswith("STAY_"):
                continue
            if m[3] in reserved:
                raise ValueError("check value in training")
            groups[m[1]][m[3]] = None
    rng, changes = random.Random(SEED), [{} for _ in range(draws)]
    for name, group in groups.items():
        values = list(group)
        rng.shuffle(values)
        if len(values) < draws:
            raise ValueError(name)
        for shift, mapping in enumerate(changes):
            mapping.update({(name, x): values[(i + shift) % len(values)] for i, x in enumerate(values)})
    data = []
    for body in bodies:
        slots = {(m[1], m[3]): rng.sample(pools[m[1]], draws) for m in score.MARK.finditer(body) if m[1].startswith("STAY_")}
        data.extend(fill(body, change | {k: v[i] for k, v in slots.items()}) for i, change in enumerate(changes))
    return data


def read(lang):
    path = HERE / lang
    def records(pattern):
        return [s for f in sorted(path.glob(pattern)) for s in f.read_text().strip().split("\n\n")]
    check = [dict(fill(s, {}), kind=f.stem.split("-")[1]) for f in sorted(path.glob("check*"))
             for s in f.read_text().strip().split("\n\n")]
    data = samples(records("[0-9]*"), check) + [fill(s, {}) for s in records("clean*")]
    pools = {p.stem: p.read_text().splitlines() for p in path.glob("STAY_*.txt")}
    reserved = {r["value"].casefold() for item in check for key in score.LISTS for r in item[key]}
    assert all(len(set(v)) == len(v) >= 60 and reserved.isdisjoint(x.casefold() for x in v) for v in pools.values())
    data += samples(records("mix*"), check, 5, pools) + samples(records("pair*") + records("long*"), check, 2, pools)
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
                seconds = time.monotonic() - self.start
                print("step seconds", seconds, "projected minutes", seconds * ((len(rows)+3)//4) * 3 / 60, flush=True)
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
            _, check = read(lang)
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


if __name__ == "__main__":
    if sys.argv[1] == "count":
        count(sys.argv[2])
    else:
        train(sys.argv[1], sys.argv[2] == "smoke", sys.argv[3], sys.argv[4], int(sys.argv[5]))

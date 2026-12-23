"""The two models that find names and addresses: one reads Cyrillic, one reads Latin letters, both read mixed text.

Only this file needs numpy, onnxruntime and tokenizers."""

import json
import os
import re
from pathlib import Path

import numpy as np
from tokenizers import Tokenizer

from places import widen

os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # read when it is imported; its builds for Linux report to their maker by default
import onnxruntime  # noqa: E402

SPECS = json.loads((Path(__file__).parent / "models.json").read_text("utf-8"))
THREADS = 2
CYRILLIC = re.compile(r"[А-Яа-яЁёІіЎў]")
LATIN = re.compile(r"[A-Za-z]")
LATIN_WORD = re.compile(r"[A-Za-z]{2}")
# Pieces of one value may stand this far apart.
BETWEEN = {"PERSON": re.compile(r"[ .\-–'’]{0,2}"), "ADDRESS": re.compile(r"[ ,.\-–/№#]{0,3}")}


class Models:
    def __init__(self, directory):
        self.ru, self.en = (Model(Path(directory) / name, SPECS[name]) for name in ("ru", "en"))

    def find(self, window):
        """Where people and addresses stand in a window: (start, end, kind)."""
        out = []
        if CYRILLIC.search(window):
            for a, b, kind in self.ru.find(window):
                if CYRILLIC.search(window, a, b) or not LATIN.search(window, a, b):
                    out.append((a, b, kind))
        if LATIN_WORD.search(window):
            out += [place for place in self.en.find(window) if not CYRILLIC.search(window, *place[:2])]
        return out


class Model:
    """A classifier of tokens: a token is hidden when all labels that hide have the threshold together."""

    def __init__(self, directory, spec):
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        self.first, self.last = self.tokenizer.encode("").ids

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = THREADS, 1
        options.enable_cpu_mem_arena = options.enable_mem_pattern = False
        options.log_severity_level = 3
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = onnxruntime.InferenceSession(
            str(directory / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.inputs = [i.name for i in self.session.get_inputs()]

        labels = json.loads((directory / "config.json").read_text("utf-8"))["id2label"]
        labels = [labels[str(i)].split("-", 1)[-1] for i in range(len(labels))]
        kind = {**dict.fromkeys(spec["person"], "PERSON"), **dict.fromkeys(spec["address"], "ADDRESS")}
        kind = [kind.get(label, label) for label in labels]
        # Numbers are the work of the rules, but their labels take part: a phone is then no house number.
        self.kinds = sorted({k for k in kind if k not in spec["stays"]})
        self.sums = np.array([[k == mine for mine in self.kinds] for k in kind], dtype=np.float64)
        self.threshold = spec["threshold"]
        self.room, self.shared = spec["tokens"] - 2, spec["shared_tokens"]

    def _read(self, ids):
        """The probability of each kind for each token; what is too long for the model is read in overlapping parts."""
        n = len(ids)
        best, edge = np.zeros((n, len(self.kinds))), np.full(n, -1.0)
        for i in range(0, max(n - self.shared, 1), self.room - self.shared):
            part = [self.first, *ids[i : i + self.room], self.last]
            part = np.array([part], dtype=np.int64)
            feed = {
                "input_ids": part,
                "attention_mask": np.ones_like(part),
                "token_type_ids": np.zeros_like(part),
            }
            p = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0][0, 1:-1]
            p = np.exp(p.astype(np.float64) - p.max(-1, keepdims=True))
            p = p / p.sum(-1, keepdims=True) @ self.sums
            # A token near a cut lacks what stands behind it: the part where it is further from a cut decides.
            here = np.arange(len(p), dtype=np.float64)
            far = np.minimum(here if i else np.inf, here[::-1] if i + self.room < n else np.inf)
            better = np.flatnonzero(far > edge[i : i + len(p)])
            edge[i + better], best[i + better] = np.broadcast_to(far, len(p))[better], p[better]
        return best

    def find(self, text):
        read = self.tokenizer.encode(text, add_special_tokens=False)
        if not read.ids:
            return []
        p = self._read(read.ids)
        out = []
        for (a, b), hidden, best in zip(read.offsets, p.sum(1), p.argmax(1)):
            while a < b and text[a].isspace():
                a += 1
            if a >= b or hidden < self.threshold:
                continue
            kind = self.kinds[best]
            between = BETWEEN.get(kind, BETWEEN["PERSON"])
            if out and out[-1][2] == kind and between.fullmatch(text, out[-1][1], a):
                out[-1][1] = max(b, out[-1][1])
            else:
                out.append([a, b, kind])
        return [(*widen(text, a, b), kind) for a, b, kind in out if kind in BETWEEN]

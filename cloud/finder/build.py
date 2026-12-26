"""Builds the two models of the finder from their pinned public sources: build.py <directory>.

What is fetched and what comes out must have the digests of models.json; anything else ends the build. Only weights and
descriptions are read, no code of a model's repository. Runs with requirements-build.txt, not on a company server."""

import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

import numpy as np
import onnx
import torch
from onnx import TensorProto, helper, numpy_helper
from onnxruntime.quantization.matmul_nbits_quantizer import MatMulNBitsQuantizer
from transformers import AutoModelForTokenClassification

MODELS = json.loads((Path(__file__).parent / "models.json").read_text("utf-8"))


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(model, to):
    for name, expected in model["source"].items():
        url = f"https://huggingface.co/{model['repository']}/resolve/{model['revision']}/{name}"
        path = to / Path(name).name
        with urllib.request.urlopen(url, timeout=60) as given, open(path, "wb") as f:
            shutil.copyfileobj(given, f)
        if digest(path) != expected:
            raise SystemExit(f"{model['repository']} {name}: sha256 {digest(path)}, expected {expected}")


def export(directory):
    """The PyTorch weights as an ONNX graph."""
    net = AutoModelForTokenClassification.from_pretrained(
        directory, use_safetensors=True, attn_implementation="eager", dtype=torch.float32
    )

    class Logits(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.net = net

        def forward(self, input_ids, attention_mask, token_type_ids=None):
            return self.net(
                input_ids=input_ids, attention_mask=attention_mask,
                **({"token_type_ids": token_type_ids} if token_type_ids is not None else {}),
            ).logits

    whole = Logits().eval()  # the whole, or the export would leave dropout on
    ids = torch.randint(5, 1000, (2, 37))
    inputs = {"input_ids": ids, "attention_mask": torch.ones_like(ids)}
    if net.config.model_type == "bert":
        inputs["token_type_ids"] = torch.zeros_like(ids)
    names = list(inputs)
    with torch.no_grad():
        torch.onnx.export(
            whole,
            tuple(inputs.values()),
            directory / "model.onnx",
            input_names=names,
            output_names=["logits"],
            opset_version=17,
            dynamo=False,
            dynamic_axes={name: {0: "b", 1: "t"} for name in (*names, "logits")},
        )


def quantize(source, target):
    """Only the weights: int8 rows for the table of tokens, 8-bit blocks for every matrix. The arithmetic stays float."""
    model = onnx.load(source)
    graph = model.graph
    weights = {t.name: t for t in graph.initializer}
    done, nodes = set(), []
    for node in graph.node:
        table = weights.get(node.input[0]) if node.op_type == "Gather" and node.input else None
        if (
            table is None
            or len(table.dims) != 2
            or table.dims[0] * table.dims[1] < 1_000_000
            or table.data_type != TensorProto.FLOAT
        ):
            nodes.append(node)
            continue
        if table.name not in done:
            done.add(table.name)
            rows = numpy_helper.to_array(table)
            scale = np.maximum(np.abs(rows).max(1, keepdims=True) / 127.0, 1e-12).astype(np.float32)
            small = np.clip(np.rint(rows / scale), -127, 127).astype(np.int8)
            graph.initializer.append(numpy_helper.from_array(small, table.name + "_i8"))
            graph.initializer.append(numpy_helper.from_array(scale, table.name + "_sc"))
        out = node.output[0]
        for part in ("i8", "sc"):
            row = helper.make_node(
                "Gather", [f"{table.name}_{part}", node.input[1]], [f"{out}_{part}"], name=f"{node.name}_{part}"
            )
            row.attribute.extend(node.attribute)
            nodes.append(row)
        nodes.append(
            helper.make_node("Cast", [out + "_i8"], [out + "_f"], name=node.name + "_cast", to=TensorProto.FLOAT)
        )
        nodes.append(helper.make_node("Mul", [out + "_f", out + "_sc"], [out], name=node.name + "_mul"))
    del graph.node[:]
    graph.node.extend(nodes)
    used = {name for node in graph.node for name in node.input}
    kept = [t for t in graph.initializer if t.name in used]
    del graph.initializer[:]
    graph.initializer.extend(kept)
    small = MatMulNBitsQuantizer(model, bits=8, block_size=32, is_symmetric=True, accuracy_level=4)
    small.process()
    onnx.save_model(
        small.model.model,
        target / "model.onnx",
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location="model.data",
        size_threshold=1024,
    )


def main(directory):
    right = True
    for name, model in MODELS.items():
        target = Path(directory) / name
        target.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as empty:
            source = Path(empty)
            fetch(model, source)
            if not (source / "model.onnx").exists():
                export(source)
            quantize(source / "model.onnx", target)
            for file in ("config.json", "tokenizer.json"):
                shutil.copy(source / file, target)
        for file in ("model.onnx", "model.data"):
            (target / file).chmod(0o644)  # onnx writes the weights for their owner alone
            built, expected = digest(target / file), model["built"].get(file)
            print(name, file, built, "as pinned" if built == expected else f"expected {expected}")
            right &= built == expected
    return 0 if right else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

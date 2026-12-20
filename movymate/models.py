"""Install the two local models with python -m movymate.models."""
import hashlib
import os
import time
from functools import lru_cache
from urllib.request import Request, urlopen

from .paths import CACHE

HOME = CACHE / "ai"
MODELS = {
    "e5": (
        "Xenova/multilingual-e5-small", "761b726dd34fb83930e26aab4e9ac3899aa1fa78",
        "ee13574a23e4384619a172d4c0c8c6b825528fde30258c56130d5e3efcc9c8f1",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
    "smol": (
        "HuggingFaceTB/SmolLM2-135M-Instruct", "12fd25f77366fa6b3b4b768ec3050bf629380bac",
        "ecc1a19eece6494e2963cf74f78ace35916e8d0b803168ddd41db00979f18e39",
        "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
    ),
}


def install(name):
    repo, revision, model_hash, token_hash = MODELS[name]
    folder = HOME / name
    folder.mkdir(exist_ok=True, parents=True)
    for remote, filename, digest in [("tokenizer.json", "tokenizer.json", token_hash),
                                     ("onnx/model_uint8.onnx", "model.onnx", model_hash)]:
        dest = folder / filename
        if dest.is_file():
            with dest.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                    continue
        url = f"https://huggingface.co/{repo}/resolve/{revision}/{remote}"
        temp = folder / f"{filename}.{os.getpid()}.part"
        print(f"Downloading {repo} {filename}", flush=True)
        for attempt in range(3):
            try:
                h = hashlib.sha256()
                with urlopen(Request(url, headers={"User-Agent": "MovyMate/1.0"}), timeout=100) as src, temp.open("wb") as out:
                    while block := src.read(1024 * 1024):
                        h.update(block)
                        out.write(block)
                if h.hexdigest() != digest:
                    raise ValueError(f"Model checksum mismatch for {dest.name}")
                temp.replace(dest)
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
            finally:
                temp.unlink(missing_ok=True)
    print(f"Verified {repo}", flush=True)


def installed(name):
    return all((HOME/name/file).is_file() for file in ("model.onnx", "tokenizer.json"))


@lru_cache(maxsize=2)
def load(name):
    import onnxruntime as ort
    from tokenizers import Tokenizer
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.enable_cpu_mem_arena = False
    session = ort.InferenceSession(str(HOME/name/"model.onnx"), opts, providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(str(HOME/name/"tokenizer.json"))
    if name == "e5":
        tok.enable_truncation(max_length=112)
        tok.enable_padding(pad_id=tok.token_to_id("<pad>") or 0, pad_token="<pad>")
    return tok, session


def choose_evidence(question, rows):
    """Constrain the LLM's generated answer to a citation in the retrieved set."""
    import numpy as np

    tok, session = load("smol")
    options = "ABC"[:len(rows)]
    evidence = []
    for key, film in zip(options, rows):
        detail = film["overview"][:135] or film["director"]
        evidence.append(f"{key}. {film['movie_name']} ({film['year']}) {film['genre'][:50]}. {detail}")
    prompt = ("<|im_start|>system\nChoose a film from the supplied catalog. Return only its letter."
              "<|im_end|>\n<|im_start|>user\n" + question.replace("<|","")[:220] + "\n" +
              "\n".join(evidence).replace("<|","") +
              "\nWhich option best fits the request?<|im_end|>\n<|im_start|>assistant\n")
    ids = np.asarray([tok.encode(prompt, add_special_tokens=False).ids],dtype=np.int64)
    feed = {"input_ids":ids, "attention_mask":np.ones_like(ids),
            "position_ids":np.arange(ids.size,dtype=np.int64)[None,:]}
    inputs = {}
    for k in session.get_inputs():
        if k.name.startswith("past_key_values"):
            # Empty KV cache for one constrained citation token.
            inputs[k.name] = np.empty((1,3,0,64),dtype=np.float32)
        else:
            inputs[k.name] = feed[k.name]
    logits = session.run(["logits"],inputs)[0][0,-1]
    allowed = [tok.encode(k, add_special_tokens=False).ids[0] for k in options]
    return int(np.argmax(logits[allowed]))


if __name__ == "__main__":
    for key in MODELS:
        install(key)

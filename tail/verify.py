"""Run the generated sampler checks on the actual freshly verified local files."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fast_tail as builder


def checked(ok, name):
    if not ok:
        raise ValueError(name)


def verify(source, candidate, node):
    checked(sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize,
            "Use Python -I -B without optimization.")
    folder = builder._tail_path
    base, dest, runtime = [folder([p]) for p in (source, candidate, node)]
    checked(not (dest.is_relative_to(base) or base.is_relative_to(dest)), "Separate inputs and outputs.")
    for path in (base, dest, HERE, runtime.parent):
        builder._tail_folder(path)
    checked(all(not p.is_relative_to(HERE) for p in (base,dest,runtime)) and
            not any(c in str(HERE) for c in "*?,"), "Separate the review files from inputs.")
    checked(runtime.name.lower() in ("node", "node.exe") and runtime.resolve()==runtime and runtime.is_file(),
            "Supply an absolute path to a trusted Node 26 executable.")
    inputs = builder._tail_inputs(base)
    product = builder._tail_payload(inputs)
    builder._tail_verify(dest, product)
    tail = builder._tail_read(dest/"js/core.js")
    checked(tail == product["js/core.js"], "Candidate changed.")
    packet = {"ordinary": inputs["js/core.js"].replace(b"\r\n",b"\n").decode(),
              "tail": tail.decode()}
    # The app and entry point are reviewed as source only.
    checked(product["index.html"].count(b"<script ") == 2, "Entry count")
    checked(product["js/app.js"].count(b".filter(([key])=>")==1, "Selector policy")
    args = [str(runtime), "--permission", "--no-addons","--no-global-search-paths",
            "--single-threaded","--v8-pool-size=1","--max-old-space-size=384",
            "--allow-fs-read="+str(HERE),str(HERE/"check.cjs")]
    env = dict(CUDA_VISIBLE_DEVICES="-1", UV_THREADPOOL_SIZE="1", NODE_DISABLE_COMPILE_CACHE="1",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    if os.name == "nt":
        env["SystemRoot"]=os.environ["SystemRoot"]
    run = subprocess.run(args,cwd=Path.cwd(),env=env,input=json.dumps(packet).encode(),
                         capture_output=True,timeout=110,
                         creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
                         if os.name=="nt" else 0)
    if run.returncode or run.stderr:
        print(run.stderr[:360].decode("utf8","replace"),file=sys.stderr)
        raise ValueError("Check failed. Require Node 26 and the complete trusted test folder.")
    checked(0 < len(run.stdout) <= 65536, "Unexpected report size")
    verified=json.loads(run.stdout)
    checked(verified.get("passed") is True, "Unconfirmed result")
    builder._tail_verify(dest,product)
    checked(builder._tail_inputs(base)==inputs, "Inputs changed during check.")
    return verified


def main():
    parser=argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for field in ("source", "candidate", "node"):
        parser.add_argument("--"+field,action="append",required=True)
    v=parser.parse_args()
    if any(len(x)!=1 for x in vars(v).values()):
        parser.error("Specify each argument once.")
    try:
        result=verify(v.source[0],v.candidate[0],v.node[0])
        print(json.dumps(result,indent=2,allow_nan=False))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError, RuntimeError):
        parser.error("Source or generated regression check refused.")


if __name__=="__main__":
    main()


"""Runs inside the container. Reads code on stdin and writes one JSON object to stdout.

This file is NOT a security boundary: the code it runs shares its process and can do
anything the process can. The container limits that, and the host distrusts the output.
"""

import json
import math
import os
import sys

import numpy as np
import pandas as pd

MAX_ROWS = 1000


def clean(value):
    """Make a value JSON-safe."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [clean(v) for v in value]
    if isinstance(value, np.ndarray | pd.Series):
        return clean(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return value if value is None or isinstance(value, str | int | bool) else str(value)


def main(path):
    code = sys.stdin.read()
    reply = os.dup(1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)

    output = {"tables": [], "charts": [], "texts": [], "error": None}

    def show_table(data):
        frame = pd.DataFrame(data).head(MAX_ROWS)
        if not isinstance(frame.index, pd.RangeIndex):
            frame = frame.reset_index()
        split = json.loads(frame.to_json(orient="split", date_format="iso", default_handler=str))
        columns = [str(name) for name in split["columns"]]
        output["tables"].append({"columns": columns, "rows": split["data"]})

    try:
        names = {
            "df": pd.read_parquet(path),
            "pd": pd,
            "np": np,
            "show_table": show_table,
            "show_chart": lambda option: output["charts"].append(clean(option)),
            "show_text": lambda text: output["texts"].append(str(text)),
        }
        exec(compile(code, "analysis", "exec"), names)
    except BaseException as error:
        output["error"] = f"{type(error).__name__}: {error}"[:500]

    with os.fdopen(reply, "w", encoding="utf-8") as stream:
        json.dump(output, stream, allow_nan=False)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/data/dataset.parquet")

"""Find the TypeSafe logo in the contest puzzle from a hand-drawn sketch.

Jev (TypeSafe's System One model) never sees the real logo. It only gets
your sketch and contact sheets of the puzzle's symbols:

1. Plain OpenCV boxes every symbol in the puzzle (about 1,450 of them).
2. Round 1: the symbols are shuffled into sheets of 80. For each sheet Jev
   answers one Choice question: "Which labeled symbol is the one the sketch
   was drawn from?" (with a "none" option). All sheets run in parallel.
3. Round 2: the 20 symbols Jev rated highest go on one final sheet and Jev
   picks again. The pick counts only if Jev rates it above "none".

Usage:
    python find_logo.py my_sketch.png
    python find_logo.py my_sketch.png --env-file /path/to/.env
"""

import argparse
import base64
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

API_URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.14.0"
USD_PER_MILLION_INPUT_TOKENS = 0.042
PER_SHEET = 80
SHEET_COLUMNS = 10
FINALISTS = 20
FINAL_COLUMNS = 5
CELL = 96

QUESTION = (
    "`doodle` is a rough hand-drawn sketch of one symbol. `sheet` shows many small "
    "symbols, each with a label such as B3 above it. Which labeled symbol in `sheet` "
    "is the one the sketch was drawn from?"
)
HERE = os.path.dirname(os.path.abspath(__file__))


class ProviderStop(Exception):
    """TypeSafe refused the key (401, 402 or 403): stop, do not retry."""


def load_key(env_file=None):
    key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    paths = [env_file] if env_file else [os.path.join(HERE, ".env")]
    for path in paths:
        if key or not path or not os.path.isfile(path):
            continue
        with open(path) as handle:
            for line in handle:
                name, sep, value = line.strip().partition("=")
                if sep and name.replace("export ", "").strip() == "TYPESAFE_API_KEY":
                    key = value.strip().strip("'\"")
    if not key:
        sys.exit("Set TYPESAFE_API_KEY (or pass --env-file).")
    return key


def find_symbols(image):
    """Box every bright symbol on the dark background. Plain OpenCV, no Jev."""
    mask = (image.max(axis=2) > 70).astype("uint8")
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), "uint8"))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return [
        (int(x), int(y), int(w), int(h))
        for x, y, w, h, _ in stats[1:]
        if 9 <= w < 70 and 9 <= h < 70
    ]


def clean_sketch(sketch):
    """Crop the sketch to its strokes, center it on white and resize to 400 px."""
    gray = cv2.cvtColor(sketch, cv2.COLOR_BGR2GRAY) if sketch.ndim == 3 else sketch
    ys, xs = np.where(gray < 128)
    if len(xs) < 20:
        raise ValueError("The sketch is empty.")
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    side = int(max(x1 - x0, y1 - y0) * 1.15) + 20
    canvas = np.full((side, side), 255, "uint8")
    ox, oy = (side - (x1 - x0)) // 2, (side - (y1 - y0)) // 2
    canvas[oy:oy + y1 - y0 + 1, ox:ox + x1 - x0 + 1] = gray[y0:y1 + 1, x0:x1 + 1]
    return cv2.cvtColor(cv2.resize(canvas, (400, 400), interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR)


def cell(image, box, size=CELL):
    """A square crop around one symbol, padded with black at the edges."""
    height, width = image.shape[:2]
    x, y, w, h = box
    half = max(w, h) / 2 + 3
    cx, cy = x + w / 2, y + h / 2
    x0, y0, x1, y1 = [int(v) for v in (cx - half, cy - half, cx + half, cy + half)]
    crop = np.zeros((y1 - y0, x1 - x0, 3), "uint8")
    X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
    crop[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0] = image[Y0:Y1, X0:X1]
    return cv2.resize(crop, (size, size), interpolation=cv2.INTER_CUBIC)


def contact_sheet(image, boxes, columns, size=CELL):
    """Lay symbols out in a labeled grid (A1, A2, ...). Returns (sheet, labels)."""
    rows = max(3, (len(boxes) + columns - 1) // columns)
    gap = 22
    sheet = np.full((rows * (size + gap), columns * (size + 8), 3), 60, "uint8")
    labels = []
    for i, box in enumerate(boxes):
        r, c = divmod(i, columns)
        label = "%s%d" % (chr(65 + r), c + 1)
        labels.append(label)
        top, left = r * (size + gap) + gap, c * (size + 8) + 4
        sheet[top:top + size, left:left + size] = cell(image, box, size)
        cv2.putText(sheet, label, (left + 4, top - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    (255, 255, 255), 1, cv2.LINE_AA)
    return sheet, labels


def png_base64(image):
    return base64.b64encode(cv2.imencode(".png", image)[1].tobytes()).decode()


class Jev:
    def __init__(self, key):
        self.key = key
        self.calls = 0
        self.tokens = 0

    def pick(self, sketch, sheet, labels):
        """One Choice call: which labeled symbol was the sketch drawn from?"""
        doodle_id, sheet_id = str(uuid.uuid4()), str(uuid.uuid4())
        criteria = {label: None for label in labels}
        criteria["none"] = {"description": "No symbol in the sheet looks like the sketch"}
        body = {
            "model": MODEL,
            "state": {"doodle": doodle_id, "sheet": sheet_id},
            "assets": {
                doodle_id: {"type": "image", "format": "png", "data_base64": png_base64(sketch)},
                sheet_id: {"type": "image", "format": "png", "data_base64": png_base64(sheet)},
            },
            "questions": {"q": {"type": "choice", "instructions": QUESTION, "criteria": criteria}},
        }
        request = urllib.request.Request(
            API_URL,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": "Bearer " + self.key,
                "Content-Type": "application/json",
                "TypeSafe-Danger-Zone-Images": "true",
                "TypeSafe-Danger-Zone-Long-Context": "true",
            },
        )
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    reply = json.load(response)
                break
            except urllib.error.HTTPError as error:
                if error.code in (401, 402, 403):
                    raise ProviderStop("TypeSafe returned HTTP %d" % error.code)
                if attempt == 2:
                    raise
            except urllib.error.URLError:
                if attempt == 2:
                    raise
            time.sleep(1 + attempt)
        self.calls += 1
        self.tokens += reply.get("usage", {}).get("input_tokens", 0)
        return reply["answers"]["q"].get("probabilities", {})

    @property
    def cost(self):
        return self.tokens * USD_PER_MILLION_INPUT_TOKENS / 1e6


def search(sketch, image, key, seed=None, on_event=None):
    """Run both rounds. Calls on_event(dict) as the search progresses."""
    emit = on_event or (lambda event: None)
    started = time.time()
    jev = Jev(key)
    sketch = clean_sketch(sketch)
    boxes = find_symbols(image)
    rng = random.Random(seed)
    rng.shuffle(boxes)
    groups = [boxes[i:i + PER_SHEET] for i in range(0, len(boxes), PER_SHEET)]
    emit({"type": "start", "symbols": len(boxes), "sheets": len(groups), "per_sheet": PER_SHEET,
          "boxes": boxes, "sketch": png_base64(sketch)})

    def round_one(index):
        sheet, labels = contact_sheet(image, groups[index], SHEET_COLUMNS)
        emit({"type": "sheet", "round": 1, "index": index, "boxes": groups[index],
              "image": png_base64(cv2.resize(sheet, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))})
        t = time.time()
        probabilities = jev.pick(sketch, sheet, labels)
        scored = [(probabilities.get(label, 0.0), box, label) for label, box in zip(labels, groups[index])]
        best = max(scored, key=lambda item: item[0])
        emit({"type": "answer", "round": 1, "index": index, "pick": best[1], "label": best[2],
              "p": round(best[0], 3), "none": round(probabilities.get("none", 0.0), 3),
              "ms": int((time.time() - t) * 1000)})
        return scored

    with ThreadPoolExecutor(max_workers=len(groups)) as pool:
        scored = [item for group in pool.map(round_one, range(len(groups))) for item in group]

    scored.sort(key=lambda item: -item[0])
    finalists = [box for _, box, _ in scored[:FINALISTS]]
    rng.shuffle(finalists)
    sheet, labels = contact_sheet(image, finalists, FINAL_COLUMNS)
    emit({"type": "sheet", "round": 2, "index": 0, "boxes": finalists, "image": png_base64(sheet)})
    t = time.time()
    probabilities = jev.pick(sketch, sheet, labels)
    final = sorted(((probabilities.get(label, 0.0), box, label) for label, box in zip(labels, finalists)),
                   key=lambda item: -item[0])
    p_best, box, label = final[0]
    p_none = probabilities.get("none", 0.0)
    emit({"type": "answer", "round": 2, "index": 0, "pick": box, "label": label, "p": round(p_best, 3),
          "none": round(p_none, 3), "ms": int((time.time() - t) * 1000),
          "ranking": [{"box": b, "label": lab, "p": round(p, 3)} for p, b, lab in final]})
    x, y, w, h = box
    result = {
        "type": "done",
        "found": p_best >= p_none,
        "box": box,
        "center": [x + w // 2, y + h // 2],
        "p": round(p_best, 3),
        "none": round(p_none, 3),
        "symbols": len(boxes),
        "calls": jev.calls,
        "input_tokens": jev.tokens,
        "cost_usd": round(jev.cost, 5),
        "seconds": round(time.time() - started, 2),
    }
    emit(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sketch", help="PNG or JPG of your hand-drawn sketch (dark lines on white)")
    parser.add_argument("--puzzle", default=os.path.join(HERE, "puzzle.jpg"))
    parser.add_argument("--env-file", help="file with a TYPESAFE_API_KEY=... line")
    parser.add_argument("--seed", type=int, help="fix the shuffle, for repeatable runs")
    args = parser.parse_args()
    sketch = cv2.imread(args.sketch)
    image = cv2.imread(args.puzzle)
    if sketch is None or image is None:
        sys.exit("Could not read the sketch or the puzzle image.")
    result = search(sketch, image, load_key(args.env_file), seed=args.seed)
    if result["found"]:
        print("Found it at (%d, %d): Jev %.0f%% sure, 'none' %.0f%%." % (
            result["center"][0], result["center"][1], result["p"] * 100, result["none"] * 100))
    else:
        print("Jev rated 'none of these' highest. Try drawing it again.")
    print("%d symbols, %d Jev calls, %.1f s, $%.4f" % (
        result["symbols"], result["calls"], result["seconds"], result["cost_usd"]))


if __name__ == "__main__":
    main()

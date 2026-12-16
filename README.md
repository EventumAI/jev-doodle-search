# Draw the TypeSafe logo. Jev finds it.

An entry for [@prodnotgod's challenge](https://x.com/prodnotgod/status/2132626327610278035): use Jev to find the TypeSafe logo among about 1,450 pink symbols.

Here Jev never gets a picture of the real logo. You draw the logo by hand, badly, and that sketch is Jev's only reference.

The idea comes from [Jevoodle](https://www.jevoodle.com), our drawing game where Jev guesses what you're drawing while you draw.

## How it works

1. **Code finds the symbols.** Plain OpenCV boxes every bright symbol in the puzzle: 1,451 of them. No Jev yet.
2. **Round 1, 19 calls at once.** The symbols are shuffled into 19 contact sheets of up to 80, each labeled A1, A2 and so on. For each sheet Jev answers one Choice question with your sketch and the sheet as images:

   > `doodle` is a rough hand-drawn sketch of one symbol. `sheet` shows many small symbols, each with a label such as B3 above it. Which labeled symbol in `sheet` is the one the sketch was drawn from?

   The options are the labels plus "none" ("No symbol in the sheet looks like the sketch").
3. **Round 2, one call.** The 20 symbols Jev rated highest across all sheets go on one final sheet, reshuffled, and Jev picks again.
4. **Code decides.** The pick counts as found only if Jev rates it above "none". Otherwise the page asks you to draw again.

A search is 20 Jev calls (`jev-1.14.0`), takes about 6 seconds and costs about $0.0032 to $0.0036 in Jev input tokens.

## How well it works

We tested it with computer-made wobbly copies of the logo:

| Sketch | Found it | Wrong symbol | Said "none" |
| --- | --- | --- | --- |
| Every line drawn, wobbly or very wobbly | 15 of 15 | 0 | 0 |
| Lines missing and very wobbly, like a vague memory | 4 of 10 | 3 | 3 |

These sketches were made by code, not by people, so a real hand drawing may do better or worse. Draw every line of the logo and it should find it.

## Run it

You need Python 3.8 or later and a TypeSafe API key.

```bash
pip install -r requirements.txt
export TYPESAFE_API_KEY=...        # or put TYPESAFE_API_KEY=... in a .env file here

python server.py                    # then open http://localhost:8765, draw, press "Find it"
python find_logo.py my_sketch.png   # or search from a saved sketch (dark lines on white)
```

The page streams each step: the symbol boxes, each sheet as Jev answers it, the final 20 and the zoom to the symbol it found.

## Files

- `find_logo.py`: the search (symbol boxes, contact sheets, the two Jev rounds) and a command line.
- `server.py`: a small local server for the drawing page. It keeps your key on your machine.
- `static/index.html`: the drawing page.
- `puzzle.jpg`: the challenge image from the post above.

Built by [Eventum](https://eventum.ai), a TypeSafe implementation partner. MIT license.

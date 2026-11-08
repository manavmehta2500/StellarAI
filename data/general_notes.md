# Offline general notes: coding, design, and understanding

These notes are written for Stellar's local retrieval. They are reference snippets, not
generated answers: `find_notes` returns the closest sections so the assistant can reason
from a reliable starting point. Roblox/Luau material lives in `roblox_notes.md` and the
official documentation index; this file covers general software work and design.

## Debugging method
Reproduce the problem first, in the smallest program that still fails. Write down what you expected, what happened instead, and the exact error text. Read the traceback or console output from the bottom up: the last line names the error, and the frame directly above it is usually where your code broke. Add one print or log line at the boundary you are unsure about rather than sprinkling prints everywhere. Change one variable at a time so you know which change mattered. When the bug disappears, revert the fix and confirm it fails again, otherwise you were testing a different path.

## Reading unfamiliar code
Start at the entry point, not at line one of the largest file. Find where the program starts (a main function, a route handler, an event listener), then follow the data: what comes in, what is validated, what is stored, what is returned. Skim function signatures before bodies. Note the naming conventions and error-handling style so your additions look native. Keep a scratch list of the five files that actually carry the logic; most repositories have far more files than load-bearing ones.

## Asking a good technical question
State the goal, the smallest relevant code, the exact error or output, and what you already tried. Include versions and the environment when behaviour depends on them. Say whether the problem is "it crashes", "it is slow", or "it does the wrong thing" — those need different evidence. A question with a reproducible example gets an answer on the first attempt much more often than a description of a symptom.

## Python pitfalls
Use `if x is None` rather than `if x == None`. Never use a mutable default argument such as `def f(items=[])`; use `None` and create the list inside the function. Lists assigned with `=` are shared, so copy with `list(x)` or `x.copy()` when both need to exist. Dictionary lookups should be guarded with `.get(key, default)` or `try/except KeyError` when absence is normal. Text files should be opened with an explicit `encoding="utf-8"`. Integer division uses `//`; `/` always returns a float. Use `pathlib.Path` for paths instead of string concatenation, which breaks across platforms. Run `python -m compileall .` before claiming code runs.

## JavaScript pitfalls
`==` performs coercion, so prefer `===`. `var` is function-scoped and hoisted; use `const` by default and `let` only when reassigning. Array methods such as `forEach` do not return a value, so use `map`, `filter`, and `reduce` for transformations. `await` only works inside an `async` function, and forgetting it returns a pending Promise rather than the value. JSON.stringify drops `undefined` properties. Parsing numbers from input needs `Number.parseInt(value, 10)` with an explicit radix, plus a check for NaN. Date arithmetic is easiest in milliseconds or with a small helper rather than manual month math.

## Version control with git
Commit in small steps where each step builds and does one thing. `git status` and `git diff` before every commit tell you what you are about to record. Write commit messages in the imperative mood: "add retry to upload", not "added stuff". Use a branch for anything risky, and merge only when tests pass. `git log --oneline --graph` shows the shape of history; `git switch -c name` creates a branch without the checkout ambiguity. If a merge conflicts, resolve it by understanding both sides, then re-run the tests before committing the resolution. Never commit secrets, dataset dumps, virtual environments, or build output; use `.gitignore`.

## Tests and verification
A test should fail before the fix and pass after it. Cover the happy path, one boundary value, and one invalid input per behaviour rather than many similar happy-path cases. Prefer deterministic tests: inject a clock or a random seed instead of sleeping. Keep tests fast enough that you actually run them. When a test is hard to write, that is usually a design signal that a unit is doing too much. Report test results as you saw them, including skips and environment limits, rather than implying full coverage.

## Performance
Measure before optimising, and state what you measured: wall-clock time, CPU time, memory, or requests. Optimise the dominant cost, not the most interesting code. Common wins are removing work from loops (hoisting lookups, caching results), avoiding repeated I/O, using the right data structure (set or dict instead of a list scan), and batching network calls. Caching adds invalidation bugs; add it only where a profile proves the need. On low-end machines, lower concurrency and image sizes before rewriting algorithms.

## Security basics
Validate input at the boundary and re-check it where it is used. Never build SQL, shell commands, or HTML by concatenating untrusted strings; use parameters, argument lists, and escaping. Treat anything from a client or the network as hostile, including headers, filenames, and file contents. Secrets belong in environment variables or a private settings file, never in source or logs. Apply least privilege to tokens and file paths. Keep dependencies patched, and prefer fewer of them. Local-only servers should bind to loopback rather than every interface.

## API and interface design
Name things for what they mean, not how they are implemented. Functions should do one thing and return a predictable shape: either a value or an error, not both mixed together. Make failure explicit with status codes or exceptions and document them. Accept narrow inputs and return stable outputs. Version anything other people depend on. For local tools, keep endpoints small and idempotent where possible, and echo back enough information that the caller can log a useful error.

## Typography
Limit a product to two typefaces at most, and often one family in several weights is enough. Use a scale rather than arbitrary sizes, for example 12, 14, 16, 20, 24, 32, 40, 48 with a consistent ratio. Body text on screen reads best between 15 and 18 pixels with line height around 1.5. Line length should sit near 45 to 75 characters; constrain the measure instead of letting text run the full width of a widescreen. Use weight and colour for hierarchy before reaching for more font sizes; avoid all-caps paragraphs, and never centre long passages.

## Spacing and layout
Pick a spacing unit, commonly 4 or 8 pixels, and use multiples for every margin and padding. Consistent spacing does more for perceived quality than decoration. Group related elements closer together than unrelated ones, so proximity communicates structure. Align to a small number of shared edges and let one element be the focal point. Use a grid for repeating content and a single column for reading. Test the layout at a narrow width; if the design breaks at 380 pixels, it is not finished.

## CSS layout and centring
Modern CSS solves nearly all centring with flexbox or grid, so avoid absolute positioning and negative margins. To centre one box both ways inside a container: `display:flex; align-items:center; justify-content:center;` on the parent, with the child sized by its content. The same result with grid is `display:grid; place-items:center;`. To centre a fixed-width block horizontally only, use `margin-inline:auto` together with a `max-width`; this is the classic `margin:0 auto` pattern and still the simplest for a page column. For text inside its own box, `text-align:center` works, but never centre long passages — keep body copy left-aligned. Vertically centring a single line of text in a fixed-height bar is a padding or `line-height` problem, not a flex problem. For a grid of cards use `display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:16px;` so it reflows without media queries. Prefer `gap` over margins between siblings, `min-height` over fixed `height`, and relative units so the layout survives zoom and narrow screens. When a layout "breaks", check for a fixed height, an overflow, or a child with no shrink allowance (`min-width:0` on flex children is the usual fix for overflowing text).

## Colour and contrast
Build a small palette: one background, one surface, one border, one primary text, one muted text, one accent, and one warning colour. Contrast is a requirement, not a preference: aim for at least 4.5:1 for body text and 3:1 for large text and interface boundaries. Do not rely on colour alone to convey state; pair it with text, an icon, or position. On dark interfaces, avoid pure black behind pure white, and use a slightly elevated surface colour plus a border to separate layers. Check the palette in a contrast tool rather than by eye.

## Components and states
Every interactive element needs visible states: default, hover, focus, active, disabled, loading, empty, and error. Focus should be a real outline or ring, not a removed default. Buttons should describe the action ("Save changes") rather than the mechanism ("Submit"). Loading should reserve layout space so the page does not jump. Empty states should explain what will appear there and how to create it. Destructive actions need confirmation or undo.

## Accessibility
Use semantic elements and label every input; a placeholder is not a label. Keep keyboard order logical and make sure every action is reachable without a mouse. Provide alt text for meaningful images and empty alt text for decoration. Do not trap focus in modals, and let Escape close them. Respect the user's reduced-motion setting for large animations. Write link text that makes sense out of context. Accessibility work usually improves clarity for everyone.

## Documentation
A README should answer: what is this, who is it for, how do I run it, what are the hard requirements, what is known to be broken, and where is the licence. Put the quick start above the architecture discussion. Show real commands with the directory they run in. Document limitations honestly next to the features they qualify. Keep an upgrade note whenever a file name, command, or output changes.

## Explaining a system
To understand something, describe it at three levels: what problem it solves, how the pieces interact, and one concrete walk-through of a single request or action. Draw the boundaries first (processes, services, modules), then the data that crosses each boundary. For each component, name its input, output, and failure mode. If you cannot explain a piece in plain language, you probably have not found its boundary yet. Write the explanation down; gaps become obvious when the words have to be chosen.

## Learning a new tool
Skim the overview for vocabulary, then build the smallest working example instead of reading everything first. Keep the official reference open for exact signatures. When something behaves unexpectedly, check the version you are actually running; most confusion comes from mismatched docs. Take short notes in your own words with the commands that worked. Revisit the overview after building something once; it will read completely differently.

## Working with a local model
A small local model is best used as a fast, private drafting and reference tool: it can restate documentation, suggest structure, and point at relevant offline notes. It cannot be trusted to be correct on its own, to know recent APIs, or to reason as reliably as a large hosted model. Give it the specific file, error, and goal. Verify generated code by reading it and running it. Keep anything private on the machine, and treat every output as a draft that needs review.

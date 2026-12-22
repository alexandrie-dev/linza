<p align="center">
  <img src="docs/assets/lemma.png" width="160" height="160" alt="Lemma, the Linza mascot, perched on a capital L">
</p>

<h1 align="center">Linza</h1>

<p align="center">
  <strong>A language for describing and checking how programs make decisions.</strong>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#event-traces">Event traces</a> ·
  <a href="#coding-agents">Coding agents</a> ·
  <a href="#documentation">Documentation</a>
</p>

Linza puts a readable `.linza` model between `spec.md` and your source code.
Start with a function's contract, zoom in on one decision, then follow it to the
implementation. You can write the model before coding or reconstruct it from existing code.

The [shop example](examples/shop/README.md) offers a 10% discount.
**Does an order of exactly 100 kopecks qualify?**

[Requirement](examples/shop/spec.md) → [Linza model](examples/shop/pricing/linza/discount.linza) → [Python implementation](examples/shop/pricing/discount.py)

```linza
linza 1
module discount "Discount rules"
fn discount(total: int) -> int "Discount in kopecks"
  requires total >= 0
  ensures total < 100 or result == total // 10
  ensures total >= 100 or result == 0
  step choose "Choose the rate"
    if total >= 100
      return total // 10
    else
      return 0
```

**Yes.** The `>=` in `choose` includes 100, so the customer saves 10 and pays 90.
The contract makes that decision testable. `requires` limits the inputs to nonnegative
totals. The two `ensures` clauses specify the discount on either side of the threshold.

<details>
<summary>What changes if the shop switches from “at least 100” to “more than 100”?</summary>

| Order total | Due with `>= 100` | Due with `> 100` |
| ---: | ---: | ---: |
| 99 | 99 | 99 |
| **100** | **90** | **100** |
| 101 | 91 | 91 |

Changing only the branch to `total > 100` gives a discount of 0 at the threshold.
That contradicts both the contract and the [example for 100](examples/shop/pricing/spec.md).
If the shop approves the new rule, update the requirement, examples, both `ensures`
clauses and the branch together. Then compare the implementation and rerun the tests.

</details>

## Quickstart

The CLI runs from the repository root with **Python 3.10+** and the standard library.
The commands below use Git and a POSIX shell. The example above uses English labels.
The bundled examples, CLI messages and detailed guides are in Russian.

```sh
git clone https://github.com/alexandrie-dev/linza.git
cd linza
model=examples/shop/pricing/linza/discount.linza
python3 -m linza check "$model"
python3 -m linza zoom "$model" --depth 1
python3 -m linza zoom "$model" --focus discount --depth 2
python3 -m linza zoom "$model" --focus discount.choose --depth 4
```

The three views show the function signature, its contract, then both branches of
`choose`. Run the first `zoom` command again to collapse the view. Each view includes
source locations and leaves the files untouched.

### Generate and check Python

Linza 1 generates Python for pure functions (`fn`) over integers and booleans.
Preview the code, then compare it byte for byte with the file in the repository.

```sh
python3 -m linza generate "$model"
python3 -m linza generate "$model" --check
```

A handwritten function can behave identically even if its source differs.
Use `verify` to compare the implementation with the model. It reads examples from
`linza-examples` blocks in the [local spec.md](examples/shop/pricing/spec.md)
and probes additional inputs around boundaries in the model.

The example that catches a change from `>=` to `>` fits on one line.

```json
{"fn":"discount.discount","args":[100],"expect":10}
```

**Only use `--allow-exec` with code you trust.** It runs the project's Python code
with your permissions.

```sh
python3 -m linza verify "$model" --allow-exec
```

For this example, Linza checks 10 inputs. A successful run means Python returned
the expected types and values and satisfied the contract on those inputs.
It gives no guarantee for other inputs.

<details>
<summary>Check the model without running project code</summary>

```sh
python3 -m linza verify "$model"
```

Linza evaluates the model against the examples and additional inputs. Even when
they agree, the command exits with status 1 because the implementation check is
still pending. Use `check` for a standalone static check of names, types and return paths.

</details>

## Event traces

Should a chat app save a partial reply if the connection drops?
The [chat requirement](examples/chat/spec.md) says to keep the visible text, warn
the user and leave history unchanged. A [`flow` model](examples/chat/linza/message.linza)
describes the order of those actions. A `flow` uses plain language for conditions
and supports trace checking. Python generation is available only for `fn`.

```sh
chat=examples/chat/linza/message.linza
python3 -m linza zoom "$chat" --focus send.receive --depth 6
python3 -m linza trace "$chat" send request show warn
```

The trace passes. Append `save` after `warn` and Linza rejects the fourth event.
`trace` checks event order only. The [application test](tests/test_flow.py) simulates
a broken connection to check which branch the [handler](examples/chat/message.py)
takes and what it saves.

## Project layout

Each source directory keeps its own models in a `linza/` subdirectory.
For functions, the CLI pairs each model with a Python file of the same name
and reads examples from the local `spec.md`.

```text
examples/shop/
├── spec.md
├── checkout.py
├── linza/
│   └── checkout.linza
└── pricing/
    ├── spec.md
    ├── discount.py
    └── linza/
        └── discount.linza
```

The repository's top-level [`linza/`](linza/) contains the CLI itself.

<details>
<summary>Check the layout, write generated code and run the tests</summary>

```sh
python3 -m linza layout examples/shop
python3 -m linza parse "$model"
python3 -m linza generate "$model" --write
```

`--write` creates a missing file, leaves an identical file untouched and refuses
to overwrite a file that differs. Review the differences and merge approved
changes by hand to preserve local edits.

Run the remaining checks only in a trusted checkout. Both commands execute project code.

```sh
python3 -m linza verify examples/shop/linza/checkout.linza --allow-exec
python3 -m unittest discover -v
```

</details>

## Coding agents

The [Linza skill](skills/linza/SKILL.md) helps an agent turn a requirement into a
model or reconstruct one from existing code. To [set up the skill](docs/skill.md),
copy the entire [`skills/linza/`](skills/linza/) directory, including its references,
to the matching path in your project. The CLI runs separately.

| Agent | Project path |
| --- | --- |
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `.agents/skills/linza/` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/linza/` |
| [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) | `.github/skills/linza/` |

Try this request in the Linza repository after loading the skill.

> Read `examples/shop/spec.md`. Expand only the discount decision. Show me the
> smallest order where `>` and `>=` give different results. Point to the contract
> and the corresponding Python branch. Leave the files unchanged.

## Documentation

| Topic | Resources |
| --- | --- |
| Language | [First module](docs/core.md) · [Linza 1 reference](BIBLE.md) · [Grammar](docs/grammar.ebnf) |
| Behavior | [Contracts and verification](docs/contracts.md) · [Flows and traces](docs/scenarios.md) |
| Implementation | [Python generation](docs/translation.md) · [Checkout model](examples/shop/linza/checkout.linza) · [Checkout code](examples/shop/checkout.py) |
| Design notes | [Syntax](docs/research/syntax.md) · [Parsing and zoom](docs/research/parser.md) · [Translation](docs/research/translator.md) · [Verification](docs/research/verifier.md) · [Agent skill](docs/research/skill.md) |

<h1 align="center">
  <img src="docs/assets/linza-ink.png" width="100%" alt="Linza. See the logic behind the code. Lemma the lemur finishes the lettering with a fountain pen.">
</h1>

<p align="center">
  <strong>Linza connects a goal to a plan, then to the decisions in your code.</strong>
</p>

<p align="center">
  <a href="#quickstart"><img src="docs/assets/contents/quickstart.svg" alt="Quickstart"></a>
  <a href="#how-it-works"><img src="docs/assets/contents/how-it-works.svg" alt="Language"></a>
  <a href="#event-traces"><img src="docs/assets/contents/event-traces.svg" alt="Traces"></a>
  <a href="#coding-agents"><img src="docs/assets/contents/coding-agents.svg" alt="Agents"></a>
  <a href="#documentation"><img src="docs/assets/contents/documentation.svg" alt="Docs"></a>
  <a href="BIBLE.md"><img src="docs/assets/contents/book.svg" alt="Read the Linza book"></a>
</p>

## Coding agents

**Open your project in Codex, Claude Code or GitHub Copilot in VS Code.** Copy the prompt below and paste it into your agent’s chat.

```text
Install the Linza skill and CLI in this project. Follow the guide at
https://github.com/alexandrie-dev/linza/blob/main/INSTALL.md

Build Linza models from the current source without changing the application code.
Check the models against the implementation wherever execution is permitted.
Set up checks to keep the models in sync with future code changes.
Show me what you modeled, any mismatches and what you couldn't verify.
```

[Installation details and verification](#agent-setup-and-verification)

<p align="center">
  <a href="examples/shop/pricing/linza/discount.linza">
    <picture>
      <source media="(max-width: 640px)" srcset="docs/assets/discount-mobile.svg">
      <img src="docs/assets/discount.svg" width="100%" alt="Add the equals sign to change &gt; to &gt;=. The discount at exactly 100 kopecks changes from 0 to 10. Totals of 99 and 109 are unaffected.">
    </picture>
  </a>
</p>

<p align="center">
  <strong>Does a total of 100 qualify?</strong><br>
  Add <code>=</code> and the price drops from 100 to 90 kopecks.<br><br>
  <a href="examples/shop/pricing/spec.md">Requirement</a> &nbsp;→&nbsp;
  <a href="examples/shop/pricing/linza/discount.linza#L8">Linza model</a> &nbsp;→&nbsp;
  <a href="examples/shop/pricing/discount.py">Python code</a>
</p>

## Quickstart

The [CLI](linza/) runs on **Python 3.10+** using only the standard library. Run these commands in a POSIX shell with Git installed.

```sh
git clone https://github.com/alexandrie-dev/linza.git
cd linza
model=examples/shop/pricing/linza/discount.linza
python3 -m linza check "$model"
python3 -m linza zoom "$model" --focus discount.choose --depth 4
```

Look for `total >= 100` in the output. The [shop](examples/shop/README.md) offers 10% off starting at 100 kopecks. The equals sign includes the first qualifying order.

*The illustrations use English labels. The CLI messages, bundled examples and book are in Russian.*

<details>
<summary><strong>Reproduce the mistake without editing any files</strong></summary>

Run the regression test in a trusted checkout. It changes the comparison in a temporary copy and checks that Linza reports both the failed example and the broken contract before calling the shop's Python function.

```sh
python3 -m unittest -v tests.test_workflow_shop.ShopWorkflow.test_hidden_tariff_change
```

The test passes when Linza catches the error. The model still passes a static check because both comparisons are legal.

</details>

## Plans

Write a goal, describe what you already have and connect actions to the facts they need and produce. Each action can open into another plan. A plan works without any Python models. Add a `ref` when you want to follow a decision into a checked function.

```sh
python3 -B -m linza plan examples/plans/shop.plan --depth 0
python3 -B -m linza plan examples/plans/shop.plan --focus quote --format mermaid
python3 -B -m linza check examples/plans/shop.plan
```

[Start with a working plan](docs/plan/README.md) · [Read the design](docs/plan/POSTULATE.md) · [Try a case where success is possible but cannot be guaranteed](examples/plans/proof.states.json)

## How it works

Start with a requirement, or work backwards from an existing Python function. The `.linza` file connects the two. It records the inputs, the promised result and the steps that produce it.

### Zoom in on one decision

A `fn` describes a pure function over integers and booleans. Here is the English version of the discount model.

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

`requires` limits the inputs to nonnegative totals. The two `ensures` clauses specify the answer on either side of the threshold. The named step `choose` shows how the function reaches that answer.

```sh
python3 -m linza zoom "$model" --depth 1                         # Signature
python3 -m linza zoom "$model" --focus discount --depth 2        # Contract
python3 -m linza zoom "$model" --focus discount.choose --depth 4 # Branches
```

Each view includes source locations. Switching views leaves the files untouched.

### Generate or verify Python

| Question | Command | What it checks |
| --- | --- | --- |
| Is the model well formed? | `check` | Syntax, names, types and return paths |
| Does the file match the generator? | `generate --check` | Byte-for-byte equality |
| Does the implementation follow the rule? | `verify --allow-exec` | Results, types and contracts on examples and additional inputs |

```sh
python3 -m linza generate "$model"          # Preview Python
python3 -m linza generate "$model" --check  # Compare with discount.py
```

The [local specification](examples/shop/pricing/spec.md) includes this case in a `linza-examples` block.

```json
{"fn":"discount.discount","args":[100],"expect":10}
```

Linza checks the model against the examples and probes values around boundaries. If the model passes, it can compare those answers with the Python function, even when the code is handwritten.

> [!WARNING]
> Use `--allow-exec` only with trusted code. It runs the project's Python files and imports with your permissions.

```sh
python3 -m linza verify "$model" --allow-exec
```

For this model, all **10 inputs** agree. A passing run establishes agreement on those inputs only.

<details>
<summary><strong>Check the model without running the implementation</strong></summary>

```sh
python3 -m linza verify "$model"
```

Even when the model agrees with the examples, this exits with status 1 because the implementation check is still pending. Use `check` for a standalone static check.

</details>

<details>
<summary><strong>Change the discount policy deliberately</strong></summary>

| Order total | Due with `>= 100` | Due with `> 100` |
| ---: | ---: | ---: |
| 99 | 99 | 99 |
| **100** | **90** | **100** |
| 101 | 91 | 91 |

If the shop approves the new threshold, change the requirement, examples, both guarantees and the branch together. Then compare the implementation and rerun the tests.

</details>

## Event traces

**Should a chat app save a partial reply if the connection drops?** The [chat requirement](examples/chat/spec.md) says to keep the visible text, warn the user and leave history unchanged.

A [`flow` model](examples/chat/linza/message.linza) describes the order of events. When the input contains text, the handler requests a reply, shows zero or more chunks, then either saves the reply or warns the user.

<p align="center">
  <a href="examples/chat/linza/message.linza"><img src="docs/assets/reply-trace.svg" width="100%" alt="After request, show can repeat zero or more times. The final event must be save or warn. A save after warn is invalid."></a>
</p>

The conditions in `flow` are written in plain language. Only `fn` supports Python generation.

```sh
chat=examples/chat/linza/message.linza
python3 -m linza zoom "$chat" --focus send.receive --depth 6
python3 -m linza trace "$chat" send request show warn
```

| Observed events | Verdict |
| --- | --- |
| `request → show → save` | Accepted. This is the completion path. |
| `request → show → warn` | Accepted. This is the interruption path. |
| `request → show → warn → save` | Rejected at event 4. A warning ends this path. |

`trace` checks event order only. The [application test](tests/test_flow.py) simulates a broken connection to check the [handler](examples/chat/message.py) and what it saves.

<details>
<summary><strong>Find the shortest trace that distinguishes two models</strong></summary>

Suppose a change labels a broken connection as a completed reply. This example changes the model in memory and compares the possible return labels for each event sequence.

```python
from pathlib import Path
from linza import parse
from linza.flow import distinguish

path = Path("examples/chat/linza/message.linza")
source = path.read_text(encoding="utf-8")
before = parse(source, path)
after = parse(source.replace('return "Обрыв"', 'return "Готово"'), path)

print(distinguish(before, after, "send"))                         # ('request', 'warn')
print(distinguish(before, after, "send", compare_returns=False))  # None
```

Both versions accept the same event sequences. The shortest one with different return labels is `request → warn`. See [how the comparison works](docs/python/flow.md).

</details>

## Agent setup and verification

Use the [copyable prompt](#coding-agents) to have your agent follow the [installation guide](INSTALL.md). The installer puts the [skill](skills/linza/SKILL.md), its references and the CLI in one project directory.

| Agent | Project directory |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `.agents/skills/linza/` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills/linza/` |
| [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) | `.github/skills/linza/` |

The [sync contract](skills/linza/references/sync.md) separates byte equality, tested behavior and observed event order. After the first successful review, check for changes from the project root (Codex example).

```sh
python3 -IB .agents/skills/linza/scripts snapshot . --check
```

This compares models, linked sources and local specifications with `linza.lock`. It cannot establish that the original model was correct or detect changes to unlisted callers. Repeat the relevant checks when anything changes.

For [manual setup](docs/skill.md), you can also copy the skill and run the CLI separately. Try this in the Linza repository.

> Read `examples/shop/spec.md`. Expand only the discount decision. Show me the smallest order where `>` and `>=` give different results. Point to the contract and the corresponding Python branch. Leave the files unchanged.

## Project layout

Each source directory has its own `linza/` folder. For functions, the CLI pairs the model with the Python file of the same name and reads examples from the local `spec.md`.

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

The top-level [`linza/`](linza/) in this repository contains the CLI itself.

<details>
<summary><strong>Check the layout, write generated code and run the tests</strong></summary>

```sh
python3 -m linza layout examples/shop
python3 -m linza parse "$model"
python3 -m linza generate "$model" --write
```

`--write` creates a missing file, leaves an identical file untouched and refuses to overwrite a file that differs. Review differences and merge approved changes by hand to preserve local edits.

Run these checks only in a trusted checkout. Both commands execute project code.

```sh
python3 -m linza verify examples/shop/linza/checkout.linza --allow-exec
python3 -m unittest discover -v
```

</details>

## Documentation

**[The Linza 1 book](BIBLE.md)** covers the language rules and the reasoning behind them. The six Python chapters pair each question with a worked example.

| Chapter | Question |
| --- | --- |
| [01 · Language](docs/python/language.md) | Which names are visible after a branch returns? |
| [02 · Logic](docs/python/logic.md) | When is it safe to reorder conditions? |
| [03 · Choice](docs/python/choice.md) | Can you move a check ahead of an early return? |
| [04 · Python](docs/python/python.md) | How do you translate a decision in either direction? |
| [05 · Contracts](docs/python/contracts.md) | What does a successful check establish? |
| [06 · Automata](docs/python/flow.md) | Which event sequence distinguishes two versions? |

**Reference** · [First module](docs/core.md) · [Grammar](docs/grammar.ebnf) · [Contracts](docs/contracts.md) · [Scenarios](docs/scenarios.md) · [Translation](docs/translation.md) · [Checkout model](examples/shop/linza/checkout.linza) · [Checkout code](examples/shop/checkout.py)

**Design notes** · [Syntax](docs/research/syntax.md) · [Parsing and zoom](docs/research/parser.md) · [Translation](docs/research/translator.md) · [Verification](docs/research/verifier.md) · [Agent skill](docs/research/skill.md)

# Level 13 — A custom Starlark rule

Code: [`starlark/defs.bzl`](../starlark/defs.bzl), used in [`starlark/BUILD.bazel`](../starlark/BUILD.bazel).

`greeting_header` takes a template file and some string attributes. It generates a C++
header, which a `cc_binary` compiles and runs. A second rule, `greeting_manifest`, reads the
first rule's output through a custom **provider**.

```bash
bazel run  //starlark:demo                         # Hello from a custom Starlark rule + Bazel!
bazel test //starlark/...                          # demo_test + manifest_test
cat bazel-bin/starlark/generated_greeting.h        # the generated file
bazel aquery //starlark:generated_greeting         # the action the rule registered
```

## The data flow

```text
greeting.h.tpl ─┐
greeting="..."  ├─► greeting_header ──(TemplateExpand action)──► generated_greeting.h
function_name   ┘        │
                         ├─ DefaultInfo(files)  ──► cc_library(hdrs) ──► cc_binary demo / cc_test
                         └─ GreetingInfo(...)   ──► greeting_manifest ──► greeting_manifest.txt ──► py_test
```

## Anatomy of the rule

### 1. Attributes: the rule's typed inputs

```python
attrs = {
    "template": attr.label(mandatory = True, allow_single_file = [".tpl"]),
    "greeting": attr.string(mandatory = True),
    "function_name": attr.string(default = "GeneratedGreeting"),
}
```

Attributes have types, which Bazel checks when it loads the BUILD file. A typo in an
attribute name, a list passed where a string is expected, or a `.txt` file passed as
`template` all fail there, before anything runs. `attr.label` attributes become
**dependency edges**, so Bazel knows the output depends on `greeting.h.tpl`. Edit the
template and the header is regenerated. Leave it alone and the action is never rerun.

### 2. Implementation function: runs at *analysis* time, not build time

```python
def _greeting_header_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name + ".h")
    ctx.actions.expand_template(template = ctx.file.template, output = out, substitutions = {...})
    return [DefaultInfo(files = depset([out])), GreetingInfo(...)]
```

The implementation function **does not generate the file**. It declares an output and
*registers an action* that will produce it. Bazel adds that action to its action graph and
runs it in the execution phase, and only if something asks for `out`. This is the core
idea behind Bazel rules:

| Phase | What happens | Here |
|---|---|---|
| Loading | BUILD files evaluated, targets created | `greeting_header(name = ...)` |
| Analysis | Rule implementations run, actions registered | `_greeting_header_impl` |
| Execution | Actions run (sandboxed, cached, possibly remote) | `TemplateExpand` writes the `.h` |

Each action has an **action key** that covers its inputs and command, shown as
`ActionKey:` in `bazel aquery`. That key is what lets the local cache and a remote cache
(Level 14) reuse results.

`expand_template` and `write` are built-in actions that run inside Bazel. For real tools,
use `ctx.actions.run(executable = ..., arguments = ..., inputs = ..., outputs = ...)`.
The same rules apply: every input and output has to be declared.

### 3. Providers: the rule's typed outputs

```python
GreetingInfo = provider(fields = {"header": ..., "greeting": ..., "function_name": ...})
```

A provider is the structured data a target passes to the targets that depend on it. This
rule returns two:

- **`DefaultInfo`** is the generic interface. It is why `cc_library(hdrs = [":generated_greeting"])`
  works: the C++ rules ask only for "the files", not for anything specific to this rule.
- **`GreetingInfo`** is specific to this rule. `greeting_manifest` reads `ctx.attr.src[GreetingInfo]`
  and gets the greeting string and function name directly, without parsing the header.

Its attribute is declared with `providers = [GreetingInfo]`, so Bazel rejects wrong
dependencies during analysis. Verified by pointing it at a C++ library:

```text
ERROR: in src attribute of greeting_manifest rule //zz_tmp_provider_check:bad:
'//cpp:hello_lib' does not have mandatory providers: 'GreetingInfo'
```

Real rulesets work the same way. `CcInfo`, `JavaInfo` and `PyInfo` are what let
`cc_library`, `java_library` and `py_library` depend on each other with type checking.

## Rule vs macro vs genrule

| | **Rule** (`rule()`) | **Macro** (a `def` in a `.bzl`) | **genrule** |
|---|---|---|---|
| What it is | A new target type with its own implementation | A function that expands into existing targets at load time | A built-in rule that runs a shell command |
| Shows up in `bazel query` as | One target of kind `greeting_header` | The targets it expands to; the macro itself disappears | A `genrule` target |
| Typed attributes | Yes, validated | Function arguments only, no Bazel typing | Fixed set (`srcs`, `outs`, `cmd`, ...) |
| Custom providers | Yes | No; it can only reuse existing rules' providers | No; only files |
| Access to toolchains / configuration | Yes (`ctx.toolchains`, `ctx.fragments`, ...) | Indirectly, through the rules it calls | Limited (`$(location)`, Make variables) |
| Portability | Uses Bazel's action API and needs no shell | Whatever it expands to | Needs bash (`cmd`); Windows needs `cmd_bat` |
| Best for | Reusable build logic with a real interface | Wrapping several rules with defaults (like the `ts_project` + `js_binary` pairs in `typescript/`) | One-off file transforms; the `release_bundle` in the root `BUILD.bazel` |

This header could have been produced by a genrule running `sed`. Making it a rule adds:
validated attributes, no dependence on the shell, a structured provider that other rules
can depend on in a type-checked way, and one obvious place to extend it later (more
outputs, toolchains, aspects).

## Exercises

1. Change `greeting` in `starlark/BUILD.bazel`, run `bazel run //starlark:demo` and see
   that only the template action and the actions downstream of it (compiling and linking
   `demo`) rerun. `--subcommands` shows them.
2. Add an `output_name` attribute so the header name isn't tied to the target name.
3. Return `CcInfo` directly (with `cc_common.create_compilation_context`) so C++ targets
   can depend on `:generated_greeting` without the intermediate `cc_library`.

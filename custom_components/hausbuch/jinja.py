"""Was ein Template als Ergebnis liefern kann.

In ``'light.a' if is_state('light.b', 'on') else 'light.c'`` wird ``light.b`` nur abgefragt,
geschaltet werden ``light.a`` oder ``light.c``. Das lässt sich nicht mit Suchmustern
unterscheiden, deshalb wird das Template zerlegt. Ausgeführt wird es nie.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
import re
from typing import Any

from jinja2 import Environment, nodes

from .const import REDACTED

ENTITY = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z0-9_]+$")
_PASS_THROUGH = frozenset(
    {"default", "d", "first", "join", "last", "list", "lower", "random", "replace", "sort"}
    | {"string", "trim", "unique", "to_json", "tojson"}
)
_MAX_TEXT = 8000


@dataclass
class Outcome:
    """Mögliche Ergebnisse eines Templates."""

    entities: list[str] = field(default_factory=list)
    prefixes: list[str] = field(default_factory=list)  # ``light.lampe_`` + etwas Berechnetes
    complete: bool = True  # alle Möglichkeiten sind bekannt
    choice: bool = False  # nur eine davon trifft zu


@lru_cache(maxsize=1)
def _environment() -> Environment:
    return Environment(extensions=["jinja2.ext.loopcontrols", "jinja2.ext.do"])


class _Reader:
    """Geht den zerlegten Baum durch und sammelt nur, was ausgegeben wird."""

    def __init__(self, variables: Mapping[str, Any]) -> None:
        self.variables: dict[str, Any] = dict(variables)
        self.result = Outcome()
        self.depth = 0

    def text(self, text: str) -> None:
        for part in re.split(r"[\s,\[\]\"']+", text):
            if ENTITY.match(part):
                if part not in self.result.entities:
                    self.result.entities.append(part)
            elif part:
                self.result.complete = False

    def unknown(self) -> None:
        self.result.complete = False

    def body(self, items: Iterable[nodes.Node]) -> None:
        for item in items:
            self.statement(item)

    def statement(self, node: nodes.Node) -> None:
        if isinstance(node, nodes.Output):
            self.output(node.nodes)
        elif isinstance(node, nodes.If):
            self.result.choice = True
            self.body(node.body)
            for branch in node.elif_:
                self.body(branch.body)
            self.body(node.else_)
        elif isinstance(node, nodes.Assign):
            if isinstance(node.target, nodes.Name):
                self.variables[node.target.name] = node.node
        elif isinstance(node, nodes.For):
            if any(True for _ in node.find_all(nodes.Output)):
                if isinstance(node.target, nodes.Name):
                    self.variables[node.target.name] = node.iter
                self.body(node.body)
        elif not isinstance(node, (nodes.ExprStmt, nodes.Macro, nodes.Import, nodes.FromImport)):
            self.unknown()

    def output(self, parts: list[nodes.Node]) -> None:
        """Ausgabe aus festem Text und Ausdrücken, etwa ``light.{{ raum }}``."""
        for index, part in enumerate(parts):
            if not isinstance(part, nodes.TemplateData):
                before = parts[index - 1] if index else None
                after = parts[index + 1] if index + 1 < len(parts) else None
                glued = (
                    isinstance(before, nodes.TemplateData) and re.search(r"[\w.]$", before.data)
                ) or (isinstance(after, nodes.TemplateData) and re.match(r"[\w.]", after.data))
                if glued:
                    self.unknown()
                else:
                    self.value(part)
                continue
            words = re.findall(r"[^\s,\[\]\"']+", part.data)
            if words and index + 1 < len(parts) and re.search(r"[\w.]$", part.data):
                self.prefix(words.pop())
            if words and index and re.match(r"[\w.]", part.data):
                words.pop(0)
                self.unknown()
            self.text(" ".join(words))

    def prefix(self, text: str) -> None:
        self.unknown()
        if re.match(r"^[a-z_][a-z0-9_]*\.[a-z0-9_]*$", text):
            self.result.prefixes.append(text)

    def value(self, node: Any) -> None:
        """Mögliche Werte eines Ausdrucks."""
        self.depth += 1
        try:
            if self.depth > 40:
                self.unknown()
            else:
                self._value(node)
        finally:
            self.depth -= 1

    def _value(self, node: Any) -> None:
        if isinstance(node, str):
            self.text(node)
        elif isinstance(node, (list, tuple)):
            for item in node:
                self.value(item)
        elif isinstance(node, nodes.Const):
            if isinstance(node.value, str):
                self.text(node.value)
            elif node.value is not None:
                self.unknown()
        elif isinstance(node, nodes.TemplateData):
            self.text(node.data)
        elif isinstance(node, (nodes.List, nodes.Tuple)):
            for item in node.items:
                self.value(item)
        elif isinstance(node, nodes.CondExpr):
            self.result.choice = True
            self.value(node.expr1)
            if node.expr2 is not None:
                self.value(node.expr2)
        elif isinstance(node, nodes.Or):
            self.result.choice = True
            self.value(node.left)
            self.value(node.right)
        elif isinstance(node, nodes.Name):
            known = self.variables.get(node.name)
            if known is None:
                self.unknown()
            else:
                # Einmal verwenden, sonst liefe ``{% set x = x %}`` im Kreis.
                del self.variables[node.name]
                self.value(known)
                self.variables[node.name] = known
        elif isinstance(node, nodes.Filter):
            if node.name in _PASS_THROUGH and node.node is not None:
                if node.name in ("first", "last", "random"):
                    self.result.choice = True
                self.value(node.node)
                if node.name in ("default", "d") and node.args:
                    self.value(node.args[0])
            elif node.name in ("select", "reject", "selectattr", "rejectattr"):
                self.result.choice = True
                self.value(node.node)
                self.without_rejected(node)
            else:
                self.unknown()
        elif isinstance(node, nodes.Add):
            if isinstance(node.left, nodes.List) or isinstance(node.right, nodes.List):
                self.value(node.left)
                self.value(node.right)
            else:
                self.joined([node.left, node.right])
        elif isinstance(node, nodes.Concat):
            self.joined(node.nodes)
        elif isinstance(node, nodes.Getitem) and isinstance(node.node, nodes.Dict):
            self.table(node.node)
        elif (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Getattr)
            and node.node.attr == "get"
            and isinstance(node.node.node, nodes.Dict)
        ):
            self.table(node.node.node)
            for item in node.args[1:]:
                self.value(item)
        else:
            self.unknown()

    def without_rejected(self, node: nodes.Filter) -> None:
        """``reject('eq', 'light.a')``: Diese Entität ist gerade nicht gemeint."""
        words = [a.value for a in node.args if isinstance(a, nodes.Const)]
        if node.name == "reject" and len(words) == 2 and words[0] in ("eq", "==", "equalto"):
            self.result.entities = [e for e in self.result.entities if e != words[1]]

    def table(self, node: nodes.Dict) -> None:
        """``{'an': 'light.a', 'aus': 'light.b'}[zustand]``"""
        self.result.choice = True
        for pair in node.items:
            self.value(pair.value)

    def joined(self, parts: list[nodes.Node]) -> None:
        first = parts[0]
        while isinstance(first, (nodes.Add, nodes.Concat)):
            first = first.left if isinstance(first, nodes.Add) else first.nodes[0]
        if isinstance(first, nodes.Const) and isinstance(first.value, str):
            self.prefix(first.value)
        else:
            self.unknown()


_OPENING = re.compile(r"\{\{|\{%|\[\[\[")
_CLOSING = {"{{": "}}", "{%": "%}", "[[[": "]]]"}


def regions(text: str) -> list[str]:
    """Text und Template-Teile abwechselnd: gerade Plätze Text, ungerade ``{{ … }}``.

    Als regulärer Ausdruck liefe die Suche bei vielen Klammern ohne Ende quadratisch.
    """
    parts: list[str] = []
    done = position = 0
    endless: set[str] = set()
    while match := _OPENING.search(text, position):
        opening = match.group(0)
        closing = _CLOSING[opening]
        end = -1 if opening in endless else text.find(closing, match.end())
        if end < 0:
            endless.add(opening)
            position = match.start() + 1
            continue
        position = end + len(closing)
        parts += [text[done : match.start()], text[match.start() : position]]
        done = position
    return [*parts, text[done:]]


def without_comments(text: str) -> str:
    """Jinja-Kommentare durch ein Leerzeichen ersetzen."""
    parts: list[str] = []
    position = 0
    while (start := text.find("{#", position)) >= 0 and (end := text.find("#}", start + 2)) >= 0:
        parts += [text[position:start], " "]
        position = end + 2
    return "".join([*parts, text[position:]])


def outcome(template: str, variables: Mapping[str, Any] | None = None) -> Outcome | None:
    """Mögliche Ergebnisse oder ``None``, wenn sich das Template nicht zerlegen lässt."""
    if len(template) > _MAX_TEXT or "[[[" in template:
        return None
    reader = _Reader(variables or {})
    try:
        reader.body(_environment().parse(template).body)
    except Exception:  # noqa: BLE001 - fremde Syntax darf nichts abbrechen
        return None
    if not reader.result.entities and not reader.result.prefixes:
        reader.result.complete = False
    return reader.result


def fixed_variables(config: Any) -> dict[str, Any]:
    """Variablen mit fester Entität, damit ``{{ lampe }}`` als Ziel erkennbar ist.

    Wird eine Variable mehrfach verschieden gesetzt, ist ihr Wert offen und sie entfällt.
    """
    found: dict[str, Any] = {}
    conflicts: set[str] = set()

    def visit(node: Any, depth: int) -> None:
        if depth > 30:
            return
        if isinstance(node, Mapping):
            for name in ("variables", "trigger_variables"):
                variables = node.get(name)
                for key, value in variables.items() if isinstance(variables, Mapping) else ():
                    if key in found and found[key] != value:
                        conflicts.add(key)
                    found[key] = value
            for key, value in node.items():
                if key not in ("data", "service_data", "variables", "trigger_variables"):
                    visit(value, depth + 1)
        elif isinstance(node, (list, tuple)):
            for value in node:
                visit(value, depth + 1)

    visit(config, 0)
    return {str(k): v for k, v in found.items() if k not in conflicts and _is_fixed(v)}


def constant_variables(config: Any, kind: str = "automation") -> list[tuple[str, Any]]:
    """Variablen, die für den ganzen Ablauf feststehen, etwa Blueprint-Einstellungen.

    Geliefert werden sie in der Reihenfolge, in der HA sie setzt, samt der Vorlagen, die sich
    vielleicht aus den vorigen berechnen lassen. Es zählt nur, was vor allem anderen gesetzt wird. Was unterwegs neu gesetzt wird
    oder eine Antwort aufnimmt, bleibt außen vor. Vorgaben eines Skripts zählen nicht, denn der
    Aufrufer darf sie überschreiben; die ersten Schritte des Skripts gelten dagegen immer.
    """
    if not isinstance(config, Mapping):
        return []
    first: list[Any] = []
    if kind == "automation":
        first += [config.get("trigger_variables"), config.get("variables")]
    steps = config.get("sequence") or config.get("actions") or config.get("action") or ()
    for step in steps if isinstance(steps, (list, tuple)) else (steps,):
        if not isinstance(step, Mapping) or "variables" not in step:
            break
        if step.get("enabled", True) is not True:
            break
        first.append(step["variables"])
    fields = config.get("fields")
    values: dict[str, Any] = {}
    for variables in first:
        if isinstance(variables, Mapping):
            values |= variables
    counts: dict[str, int] = {}

    def visit(node: Any, depth: int) -> None:
        if depth > 40:
            return
        if isinstance(node, Mapping):
            if isinstance(answer := node.get("response_variable"), str):
                counts[answer] = counts.get(answer, 0) + 2
            for name in ("variables", "trigger_variables"):
                variables = node.get(name)
                for key in variables if isinstance(variables, Mapping) else ():
                    counts[key] = counts.get(key, 0) + 1
            for key, value in node.items():
                if key not in ("data", "service_data", "variables", "trigger_variables"):
                    visit(value, depth + 1)
        elif isinstance(node, (list, tuple)):
            for value in node:
                visit(value, depth + 1)

    visit(config, 0)
    if kind != "automation" and isinstance(fields, Mapping):
        # Ein Schritt, der eine Angabe überschreibt, rechnet meist mit ihr weiter.
        values = {k: v for k, v in values.items() if k not in fields}
    return [
        (str(k), v)
        for k, v in values.items()
        if counts.get(k) == 1 and k not in _BUILT_IN and not _is_hidden(v)
    ]


# Diese Namen setzt HA selbst.
_BUILT_IN = frozenset({"repeat", "wait", "trigger", "this", "context"})


def _is_hidden(value: Any) -> bool:
    """Geschwärztes ist kein Wert, mit dem sich rechnen lässt."""
    if isinstance(value, str):
        return REDACTED in value
    if isinstance(value, Mapping):
        return any(_is_hidden(v) for v in value.values())
    return isinstance(value, (list, tuple)) and any(_is_hidden(v) for v in value)


def _has_template(value: Any) -> bool:
    if isinstance(value, str):
        return "{{" in value or "{%" in value or "{#" in value
    if isinstance(value, Mapping):
        # {"__input__": …} ist eine nicht eingesetzte Einstellung: Wert unbekannt.
        return "__input__" in value or any(_has_template(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_template(v) for v in value)
    return not isinstance(value, (bool, int, float, type(None)))


def _is_fixed(value: Any) -> bool:
    items = value if isinstance(value, (list, tuple)) else [value]
    return bool(items) and all(isinstance(v, str) and ENTITY.match(v) for v in items)

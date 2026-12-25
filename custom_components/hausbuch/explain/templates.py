"""Übersetzt einfache Jinja-Ausdrücke in Satzteile.

Die Vorlage wird mit Jinjas eigenem Parser zerlegt und nie ausgeführt. Was nicht eindeutig
übersetzbar ist, löst intern ``Unsupported`` aus; der Aufrufer zeigt dann den Code.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, replace
from functools import lru_cache
import re
from typing import TYPE_CHECKING, Any, NoReturn

from jinja2 import Environment, TemplateError, nodes

from ..const import REDACTED

if TYPE_CHECKING:
    from .engine import Phrases

MAX_TEMPLATE = 4000
MAX_DEPTH = 25

# Filter, die an der Bedeutung eines Vergleichs nichts ändern
_PASS_FILTERS = frozenset({"float", "int", "round", "default", "d", "string", "trim"})
_CASE_FILTERS = frozenset({"lower"})
_PASS_CALLS = frozenset({"float", "int"})
_INVERT = {
    "eq": "ne",
    "ne": "eq",
    "gt": "lteq",
    "lteq": "gt",
    "lt": "gteq",
    "gteq": "lt",
    "in": "notin",
    "notin": "in",
}
_SWAP = {"eq": "eq", "ne": "ne", "gt": "lt", "lt": "gt", "gteq": "lteq", "lteq": "gteq"}
_BOOLEAN_DOMAINS = frozenset(
    {
        "automation",
        "binary_sensor",
        "fan",
        "input_boolean",
        "light",
        "schedule",
        "script",
        "siren",
        "switch",
    }
)
_MOMENTS = frozenset({"input_datetime", "sensor", "datetime", "input_button", "button", "event"})
_TEMPLATE_MARK = re.compile(r"\{\{|\{%|\{#")


class Unsupported(Exception):
    """Die Vorlage lässt sich nicht sicher übersetzen."""


@dataclass(frozen=True, slots=True)
class Value:
    """Ein Wert innerhalb einer Vorlage."""

    kind: str  # const, state, attr, trigger, clock, name, sum, age, trigger_id
    nominative: str = ""
    dative: str = ""
    short: str = ""
    entity: str = ""
    constant: Any = None
    numeric: bool = False
    spare: Any = None  # Zahl, die ohne Messwert gilt: ``float(0)``
    cut: str = ""  # „int“ oder „round“: Nachkommastellen fallen vor dem Vergleich weg


def is_template(value: Any) -> bool:
    """Ob ein Wert Jinja enthält."""
    return isinstance(value, str) and _TEMPLATE_MARK.search(value) is not None


@lru_cache(maxsize=512)
def _parse(text: str) -> nodes.Template | None:
    if len(text) > MAX_TEMPLATE:
        return None
    try:
        # Nur zerlegen, niemals ausführen
        return Environment(autoescape=False).parse(text)
    except TemplateError, RecursionError, ValueError, AssertionError:
        return None


def _fail() -> NoReturn:
    raise Unsupported


class TemplateReader:
    """Liest Vorlagen im Namen eines ``Phrases``-Objekts."""

    def __init__(self, phrases: Phrases) -> None:
        """Merkt sich, wer Namen und Sätze liefert."""
        self._local: dict[str, tuple[bool, Any]] = {}
        self._only_choice = False
        self._guarded: set[str] = set()  # Entitäten, deren Wert nebenan schon geprüft wird
        # Ein Teil der letzten Bedingung ließ sich nicht übersetzen
        self.partial = False
        self._p = phrases

    # -- Öffentlich ---------------------------------------------------------------------------

    def condition(self, template: str) -> str | None:
        """Satzteil für eine Bedingung oder ``None``."""
        try:
            expr, variables = self._single(template)
            return self._cond(expr, False, variables, 0)
        except Exception:  # noqa: BLE001 - unlesbare Vorlagen bleiben Code
            return None

    def value(self, template: str) -> str | None:
        """Beschreibung eines einzelnen berechneten Werts oder ``None``."""
        try:
            expr, variables = self._single(template)
            return self._describe(expr, variables, 0)
        except Exception:  # noqa: BLE001 - unlesbare Vorlagen bleiben Code
            return None

    def text(self, template: str) -> tuple[str, bool]:
        """Freitext mit Platzhaltern für Ausdrücke; zweiter Wert: alles übersetzt?"""
        gap = self._p.t("template_gap")
        tree = _parse(template)
        if tree is None:
            return gap, False
        out: list[str] = []
        complete = True
        variables: dict[str, nodes.Node] = {}
        for node in tree.body:
            if isinstance(node, nodes.Assign) and isinstance(node.target, nodes.Name):
                variables[node.target.name] = node.node
                continue
            if isinstance(node, nodes.If):
                shown = self._choice_text(node, variables)
                # Was in einem Zweig neu gesetzt wird, steht danach nicht mehr fest.
                for inner in node.find_all(nodes.Assign):
                    if isinstance(inner.target, nodes.Name):
                        variables[inner.target.name] = nodes.Name("?", "load")
                if shown:
                    out.append(shown)
                    continue
            if not isinstance(node, nodes.Output):
                for inner in node.find_all(nodes.Assign):
                    if isinstance(inner.target, nodes.Name):
                        variables[inner.target.name] = nodes.Name("?", "load")
                out.append(gap)
                complete = False
                continue
            for part in node.nodes:
                if isinstance(part, nodes.TemplateData):
                    out.append(part.data)
                    continue
                try:
                    own = any(x.name in variables for x in part.find_all(nodes.Name)) or (
                        isinstance(part, nodes.Name) and part.name in variables
                    )
                    if not own and isinstance(fixed := self._fixed_text(part), str):
                        out.append(fixed)
                        continue
                    shown = self._describe(part, variables, 0)
                    if not shown.startswith("["):
                        shown = self._p.t("template_in_text", x=shown)
                    out.append(shown)
                except Exception:  # noqa: BLE001 - unlesbare Vorlagen bleiben Code
                    out.append(gap)
                    complete = False
        text = "".join(out).replace("[[", "[").replace("]]", "]")
        # Mehrere Lücken hintereinander sagen nicht mehr als eine.
        return re.sub(rf"{re.escape(gap)}(?:\s*{re.escape(gap)})+", gap, text), complete

    def _choice_text(self, node: nodes.If, variables: dict[str, nodes.Node]) -> str:
        """``{% if %}`` mitten in einem Text, oder nichts, wenn es unlesbar ist."""
        try:
            chosen = self._if_as_expression(node)
            if (fixed := self._fixed_choice(chosen)) is not None:
                return fixed
            shown = self._describe(chosen, variables, 0)
        except Exception:  # noqa: BLE001 - unlesbare Vorlagen bleiben Code
            return ""
        return shown if shown.startswith("[") else self._p.t("template_in_text", x=shown)

    def _fixed_choice(self, node: nodes.Node) -> str | None:
        """Text des Zweigs, der mit den festen Einstellungen gilt."""
        while isinstance(node, nodes.CondExpr) and node.expr2 is not None:
            if (holds := self._verdict(node.test, 0)) is None:
                return None
            node = node.expr1 if holds else node.expr2
        return self._fixed_text(node)

    def _fixed_text(self, node: nodes.Node) -> str | None:
        try:
            value = self._known(node)
        except Unsupported, KeyError, TypeError:
            return None
        plain = isinstance(value, (str, int, float)) and not isinstance(value, bool)
        return str(value) if plain and "{" not in str(value) else None

    # -- Aufbau -------------------------------------------------------------------------------

    def _single(self, template: str) -> tuple[nodes.Node, dict[str, nodes.Node]]:
        """Der eine Ausdruck einer Vorlage, davor sind nur Zuweisungen erlaubt."""
        tree = _parse(template)
        if tree is None:
            _fail()
        variables: dict[str, nodes.Node] = {}
        found: list[nodes.Node] = []
        for node in tree.body:
            if isinstance(node, nodes.Assign) and isinstance(node.target, nodes.Name):
                if node.target.name in variables or found:
                    _fail()
                variables[node.target.name] = node.node
            elif isinstance(node, nodes.Output):
                for part in node.nodes:
                    if isinstance(part, nodes.TemplateData):
                        if part.data.strip():
                            _fail()
                        continue
                    found.append(part)
            elif isinstance(node, nodes.If):
                found.append(self._if_as_expression(node))
            else:
                _fail()
        if len(found) != 1:
            _fail()
        return found[0], variables

    def _if_as_expression(self, node: nodes.If) -> nodes.Node:
        """``{% if x %}a{% else %}b{% endif %}`` als Ausdruck ``a if x else b``."""
        try:
            return self._yes_no_block(node)
        except Unsupported:
            pass
        other: nodes.Node = self._branch(node.else_)
        for inner in reversed(node.elif_):
            other = nodes.CondExpr(inner.test, self._branch(inner.body), other)
        return nodes.CondExpr(node.test, self._branch(node.body), other)

    def _branch(self, body: list[nodes.Node]) -> nodes.Node:
        """Die eine Ausgabe eines Zweigs. Unlesbares fällt erst auf, wenn es gebraucht wird."""
        parts: list[nodes.Node] = []
        for node in body:
            if isinstance(node, nodes.If):
                parts.append(self._if_as_expression(node))
            elif isinstance(node, nodes.Output):
                parts += [
                    x
                    for x in node.nodes
                    if not (isinstance(x, nodes.TemplateData) and not x.data.strip())
                ]
            else:
                return nodes.Name("?", "load")
        if len(parts) != 1:
            return nodes.Name("?", "load")
        if not isinstance(parts[0], nodes.TemplateData):
            return parts[0]
        text = parts[0].data.strip()
        fixed: Any = {"True": True, "False": False}.get(text, text)
        if re.fullmatch(r"-?(0|[1-9]\d*)", text):
            fixed = int(text)
        elif re.fullmatch(r"-?(0|[1-9]\d*)\.\d+", text):
            fixed = float(text)
        return nodes.Const(fixed)

    @staticmethod
    def _yes_no_block(node: nodes.If) -> nodes.Node:
        """``{% if x %}true{% else %}false{% endif %}`` ist einfach ``x``."""

        def constant(body: list[nodes.Node]) -> str:
            if len(body) != 1 or not isinstance(body[0], nodes.Output):
                _fail()
            parts = body[0].nodes
            if len(parts) != 1:
                _fail()
            if isinstance(parts[0], nodes.TemplateData):
                return parts[0].data.strip().lower()
            if isinstance(parts[0], nodes.Const):
                return str(parts[0].value).strip().lower()
            _fail()

        if node.elif_:
            _fail()
        if not node.else_ and len(node.body) == 1 and isinstance(node.body[0], nodes.Output):
            # Ohne „sonst“ bleibt der Text leer, und das zählt als „nein“.
            inner = [
                x
                for x in node.body[0].nodes
                if not (isinstance(x, nodes.TemplateData) and not x.data.strip())
            ]
            if len(inner) != 1:
                _fail()
            if not isinstance(inner[0], nodes.TemplateData):
                return nodes.And(node.test, inner[0])
            if inner[0].data.strip().lower() == "true":
                return node.test
            _fail()
        yes, no = constant(node.body), constant(node.else_)
        if (yes, no) == ("true", "false"):
            return node.test
        if (yes, no) == ("false", "true"):
            return nodes.Not(node.test)
        _fail()

    # -- Feststehendes -----------------------------------------------------------------------

    def known(self, template: str, *, only_choice: bool = False) -> Any:
        """Wert einer Vorlage, die nur mit Feststehendem rechnet, sonst ``None``.

        ``only_choice``: Hat eine Liste nur einen Eintrag, gilt er auch bei unbekannter Nummer.
        """
        self._only_choice = only_choice
        tree = _parse(template)
        if tree is None:
            return None
        self._local = {}
        try:
            found: list[Any] = []
            self._fold(tree.body, found, 0)
            return found[0] if len(found) == 1 else None
        except Exception:  # noqa: BLE001 - dann eben nicht
            return None
        finally:
            self._local = {}

    def _fold(self, body: list[nodes.Node], found: list[Any], depth: int) -> None:
        """Zuweisungen und Verzweigungen mit festen Werten nachvollziehen."""
        if depth > MAX_DEPTH:
            _fail()
        for node in body:
            if isinstance(node, nodes.Assign) and isinstance(node.target, nodes.Name):
                try:
                    self._local[node.target.name] = (True, self._known(node.node))
                except Unsupported, KeyError, TypeError:
                    self._local[node.target.name] = (False, None)
            elif isinstance(node, nodes.If):
                for test, inner in [
                    (node.test, node.body),
                    *((x.test, x.body) for x in node.elif_),
                ]:
                    if self._truth(test):
                        self._fold(inner, found, depth + 1)
                        break
                else:
                    self._fold(node.else_, found, depth + 1)
            elif isinstance(node, nodes.Output):
                for part in node.nodes:
                    if not isinstance(part, nodes.TemplateData):
                        found.append(self._known(part))
                    elif text := part.data.strip():
                        # Klein geschrieben bleibt es in HA ein Text, und der gilt als „ja“.
                        found.append({"[]": [], "True": True, "False": False}.get(text, text))
            else:
                _fail()

    def _truth(self, node: nodes.Node) -> bool:
        """Wahrheitswert innerhalb der Vorlage; unbekannt wirft ``Unsupported``."""
        if (fixed := self._verdict(node, 0)) is not None:
            return fixed
        return bool(self._known(node))

    def targets(self, template: str) -> tuple[list[str], str] | None:
        """``expand(lampen) | selectattr('domain', …)``: gemeinte Entitäten und Zustand.

        Eine alte ``group.…`` kann beliebige Mitglieder haben, dann bleibt es offen.
        """
        try:
            node, variables = self._single(template)
            return None if variables else self._expanded(node)
        except Exception:  # noqa: BLE001 - dann eben nicht
            return None

    def _expanded(self, node: nodes.Node) -> tuple[list[str], str] | None:
        try:
            filters: list[nodes.Filter] = []
            while isinstance(node, nodes.Filter) and node.node is not None:
                filters.append(node)
                node = node.node
            if not (
                isinstance(node, nodes.Call)
                and isinstance(node.node, nodes.Name)
                and node.node.name == "expand"
                and len(node.args) == 1
            ):
                return None
            base = self._known(node.args[0])
            items = [base] if isinstance(base, str) else list(base)
            if not all(
                self._is_entity(x) and x.split(".")[0] not in ("group", "zone") for x in items
            ):
                return None
            state = ""
            for step in reversed(filters):
                if step.name == "selectattr" and len(step.args) == 3:
                    key, test, wanted = (self._constant(a, {}) for a in step.args)
                    options = [wanted] if isinstance(wanted, str) else list(wanted)
                    if test not in ("eq", "==", "equalto", "in"):
                        return None
                    if key == "domain":
                        items = [x for x in items if x.split(".")[0] in options]
                    elif key == "state" and len(options) == 1 and not state:
                        state = options[0]
                    else:
                        return None
                elif step.name not in ("list", "map"):
                    return None
        except Exception:  # noqa: BLE001 - dann eben nicht
            return None
        return items, state

    def named(self, template: str) -> list[str]:
        """Gesuchte Anzeigenamen in ``states | selectattr('attributes.friendly_name', …)``."""
        try:
            node, variables = self._single(template)
            while isinstance(node, nodes.Filter) and node.node is not None:
                if node.name == "selectattr" and len(node.args) == 3:
                    key, test, wanted = (self._constant(a, variables) for a in node.args)
                    names = [wanted] if isinstance(wanted, str) else wanted
                    if (
                        key in ("attributes.friendly_name", "name")
                        and test in ("in", "eq", "==", "equalto")
                        and isinstance(names, (list, tuple))
                        and all(isinstance(x, str) for x in names)
                    ):
                        return list(names)
                elif node.name not in ("list", "map", "selectattr", "unique", "sort"):
                    break
                node = node.node
        except Exception:  # noqa: BLE001 - dann bleibt es beim Code
            return []
        return []

    def verdict(self, template: str) -> bool | None:
        """Ob eine Bedingung mit den Einstellungen immer (True) oder nie (False) zutrifft."""
        with contextlib.suppress(Exception):  # im Zweifel offen
            expr, variables = self._single(template)
            if not variables and (fixed := self._verdict(expr, 0)) is not None:
                return fixed
        value = self.known(template)
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        return value if isinstance(value, bool) else None

    def _verdict(self, node: nodes.Node, depth: int) -> bool | None:
        if depth > MAX_DEPTH:
            return None
        if isinstance(node, nodes.Not):
            inner = self._verdict(node.node, depth + 1)
            return None if inner is None else not inner
        if isinstance(node, (nodes.And, nodes.Or)):
            with contextlib.suppress(Unsupported, KeyError, TypeError):
                value = self._known(node)
                return value if isinstance(value, bool) else None
            stop = isinstance(node, nodes.Or)  # dieser Wert entscheidet allein
            found = [self._verdict(x, depth + 1) for x in (node.left, node.right)]
            if stop and found[0] is None and not self._gives_bool(node.left):
                return None  # ``x or true`` liefert ``x``, und das muss kein „ja“ sein.
            if stop in found:
                return stop
            return None if None in found else not stop
        try:
            if isinstance(node, nodes.Compare) and len(node.ops) == 1:
                live = self._p.live
                if (
                    live is not None
                    and node.ops[0].op == "eq"
                    and self._path(node.expr) == ["trigger", "id"]
                    and self._known(node.ops[0].expr) not in live
                ):
                    return False  # Diesen Auslöser gibt es nicht oder er bewirkt nichts.
                left, right = self._known(node.expr), self._known(node.ops[0].expr)
                compare = {
                    "eq": lambda: left == right,
                    "ne": lambda: left != right,
                    "in": lambda: left in right,
                    "notin": lambda: left not in right,
                    "gt": lambda: left > right,
                    "gteq": lambda: left >= right,
                    "lt": lambda: left < right,
                    "lteq": lambda: left <= right,
                }
                return bool(compare[node.ops[0].op]())
            # Nur echte Wahrheitswerte: Einen Text deutet HA als Bedingung anders als Python.
            value = self._known(node)
        except Unsupported, KeyError:
            return None
        return value if isinstance(value, bool) else None

    def is_yes_no(self, template: str) -> bool:
        """Ob die Vorlage sicher „ja“ oder „nein“ liefert und keinen Wert."""
        try:
            return self._gives_bool(self._single(template)[0])
        except Exception:  # noqa: BLE001
            return False

    def is_joined(self, template: str, kind: str) -> bool:
        """Ob im Satz „oder“ steht, wo außen „und“ gilt, oder umgekehrt."""
        try:
            node = self._single(template)[0]
        except Exception:  # noqa: BLE001
            return False
        negate = False
        while isinstance(node, nodes.Not):
            node, negate = node.node, not negate
        if kind == "not":
            return isinstance(node, (nodes.And, nodes.Or))
        # Verneint wird aus „und“ ein „oder“.
        return isinstance(node, nodes.And if (kind == "or") != negate else nodes.Or)

    def _gives_bool(self, node: nodes.Node) -> bool:
        if isinstance(node, nodes.Name):
            return node.name in self._p.flags
        if isinstance(node, nodes.Filter):
            return node.name == "bool"
        if isinstance(node, (nodes.And, nodes.Or)):
            return self._gives_bool(node.left) and self._gives_bool(node.right)
        if isinstance(node, nodes.Call) and isinstance(node.node, nodes.Name):
            return node.node.name in ("is_state", "is_state_attr", "has_value")
        return isinstance(node, (nodes.Compare, nodes.Not, nodes.Test))

    def _known(self, node: nodes.Node) -> Any:
        """Wert, der ohne laufendes Home Assistant feststeht."""
        constants = self._p.constants
        if isinstance(node, nodes.Name) and node.name in self._local:
            sure, value = self._local[node.name]
            return value if sure else _fail()
        if isinstance(node, (nodes.And, nodes.Or)):
            left = self._known(node.left)
            decided = bool(left) is isinstance(node, nodes.Or)
            return left if decided else self._known(node.right)
        if isinstance(node, nodes.Not):
            return not self._known(node.node)
        if isinstance(node, nodes.Compare):
            fixed = self._verdict(node, 0)
            return _fail() if fixed is None else fixed
        if isinstance(node, nodes.Name):
            if node.name in constants:
                return constants[node.name]
            _fail()
        if self._path(node) == ["trigger", "id"]:
            if len(live := self._p.live or ()) == 1:
                return next(iter(live))
            _fail()
        if isinstance(node, nodes.Getattr):
            inner = self._known(node.node)
            if isinstance(inner, dict) and node.attr in inner:
                return inner[node.attr]
            _fail()
        if isinstance(node, nodes.Getitem):
            inner = self._known(node.node)
            try:
                key = self._known(node.arg)
            except Unsupported:
                if self._only_choice and isinstance(inner, (list, tuple)) and len(inner) == 1:
                    return inner[0]
                raise
            if isinstance(inner, dict) and key in inner:
                return inner[key]
            if isinstance(inner, (list, tuple)) and type(key) is int and 0 <= key < len(inner):
                return inner[key]
            _fail()
        if (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Getattr)
            and node.node.attr == "split"
            and len(node.args) == 1
            and not node.kwargs
        ):
            inner, mark = self._known(node.node.node), self._known(node.args[0])
            if isinstance(inner, str) and isinstance(mark, str) and mark:
                return inner.split(mark)
            _fail()
        if (
            isinstance(node, nodes.Filter)
            and node.node is not None
            and node.name in ("select", "selectattr", "map", "reject", "rejectattr")
        ):
            if (found := self._expanded(node)) is not None and not found[0]:
                return []
            return [] if self._known(node.node) == [] else _fail()
        if isinstance(node, nodes.Filter) and node.node is not None and not node.args:
            inner = self._known(node.node)
            if node.name in ("length", "count") and isinstance(inner, (str, list, tuple, dict)):
                return len(inner)
            if node.name == "list" and isinstance(inner, (list, tuple)):
                return list(inner)
            _fail()
        if (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Name)
            and node.node.name == "expand"
            and len(node.args) == 1
        ):
            return [] if self._known(node.args[0]) == [] else _fail()
        value = self._constant(node, {})
        # Hinter zwei geschwärzten Stellen stehen meist verschiedene Werte.
        return _fail() if REDACTED in str(value) else value

    # -- Bedingungen --------------------------------------------------------------------------

    def _cond(
        self,
        node: nodes.Node,
        negate: bool,
        variables: dict[str, nodes.Node],
        depth: int,
    ) -> str:
        if depth > MAX_DEPTH:
            _fail()
        p = self._p
        if isinstance(node, nodes.Not):
            return self._cond(node.node, not negate, variables, depth + 1)
        if isinstance(node, (nodes.And, nodes.Or)):
            both = isinstance(node, nodes.And) != negate
            parts = []
            # Was mit den Einstellungen ohnehin feststeht, trägt nichts zum Satz bei.
            neutral = isinstance(node, nodes.And)
            every = self._flatten(node, type(node))
            open_parts = [x for x in every if self._verdict(x, 0) is not neutral]
            unread = False
            before = self._guarded
            if both:
                self._guarded = before | {x for part in every if (x := self._guard(part))}
            for part in open_parts or every:
                try:
                    clause = self._cond(part, negate, variables, depth + 1)
                except Unsupported:
                    unread = True
                    continue
                inner = part
                while isinstance(inner, nodes.Not):
                    inner = inner.node
                parts.append(f"({clause})" if isinstance(inner, (nodes.And, nodes.Or)) else clause)
            self._guarded = before
            if unread:
                if not parts:
                    _fail()
                self.partial = True
                parts.append(p.t("rest_in_code"))
            word = p.t("and") if both else p.t("or")
            return f" {word} ".join(parts)
        if isinstance(node, nodes.Compare):
            return self._compare(node, negate, variables, depth)
        if isinstance(node, nodes.Const) and isinstance(node.value, bool):
            return p.t("always" if node.value != negate else "never")
        if isinstance(node, nodes.Name) and node.name in variables:
            rest = {k: v for k, v in variables.items() if k != node.name}
            return self._cond(variables[node.name], negate, rest, depth + 1)
        if isinstance(node, nodes.Filter) and node.name == "bool" and node.node is not None:
            value = self._value(node.node, variables, depth + 1)
            if (spare := self._spare(node, variables)) and value.kind != "var":
                _fail()
            if value.kind == "state" and value.entity.split(".")[0] in _BOOLEAN_DOMAINS:
                return p.state_clause(value.entity, ["on"], negate)
            if value.kind == "var":
                return self._var_holds(value, negate, spare)
            _fail()
        if isinstance(node, nodes.Call) and isinstance(node.node, nodes.Name):
            return self._call(node.node.name, node, negate, variables, depth)
        if isinstance(node, nodes.Test):
            return self._test(node, negate, variables, depth)
        if self._path(node) == ["wait", "completed"]:
            return p.t("wait_none" if negate else "wait_some")
        value = self._value(node, variables, depth + 1)
        if value.kind == "var":
            return self._var_holds(value, negate, self._spare(node, variables))
        _fail()

    def _var_holds(self, value: Value, negate: bool, spare: bool) -> str:
        if value.constant == "match":
            _fail()  # Fast jeder nachgeschlagene Wert gilt als „ja“.
        key = ("var_off_given" if negate else "var_on_missing") if spare else None
        return self._p.t(key or ("var_false" if negate else "var_true"), s=value.nominative)

    def _spare(self, node: nodes.Node, variables: dict[str, nodes.Node]) -> bool:
        """Ob ``x | default(true)`` ohne Angabe „ja“ ergibt."""
        while isinstance(node, nodes.Filter) and node.node is not None:
            if node.name in ("default", "d", "bool") and node.args:
                return bool(self._constant(node.args[0], variables))
            node = node.node
        return False

    def _guard(self, node: nodes.Node) -> str:
        """Entität, für die ``is_number(…)`` oder ``has_value(…)`` einen Wert verlangt."""
        if not (isinstance(node, nodes.Call) and isinstance(node.node, nodes.Name) and node.args):
            return ""
        with contextlib.suppress(Unsupported):
            if node.node.name == "has_value":
                return str(self._constant(node.args[0], {}))
            if node.node.name == "is_number":
                return self._value(node.args[0], {}, 0).entity
        return ""

    def _test(
        self, node: nodes.Test, negate: bool, variables: dict[str, nodes.Node], depth: int
    ) -> str:
        """``x is none``, ``x is defined``."""
        p = self._p
        if node.name not in ("none", "defined") or node.args:
            _fail()
        missing = (node.name == "none") != negate
        if self._path(node.node) == ["wait", "trigger"]:
            return p.t("wait_none" if missing else "wait_some")
        if said := self._never_ran(node.node, missing, variables):
            # ``None`` ist auch „definiert“: Das sagt nichts darüber, ob es einen Wert gibt.
            return said if node.name == "none" else _fail()
        value = self._value(node.node, variables, depth + 1)
        if value.kind != "var" and (value.kind != "attr" or node.name == "defined"):
            _fail()
        return p.t("var_missing" if missing else "var_given", s=value.nominative)

    def _never_ran(
        self, node: nodes.Node, missing: bool, variables: dict[str, nodes.Node]
    ) -> str | None:
        """Noch nie gelaufen, oder der Auslöser hatte vorher keinen Wert."""
        p, path = self._p, self._path(node)
        if path in (["trigger", "from_state"], ["trigger", "to_state"]):
            which = "before" if path[1] == "from_state" else "after"
            return p.t(f"{which}_missing" if missing else f"{which}_given")
        name = p.t("this_routine") if path == ["this", "attributes", "last_triggered"] else ""
        if path is None and isinstance(node, nodes.Call) and len(node.args) == 2:
            with contextlib.suppress(Unsupported):
                entity, attribute = (self._constant(x, variables) for x in node.args)
                if attribute == "last_triggered" and self._is_entity(entity):
                    name = p.entity(entity)
        return p.t("ran_never" if missing else "ran_once", x=name) if name else None

    def _amount(self, node: nodes.Node, variables: dict[str, nodes.Node], depth: int):
        """Das Gezählte in ``x | length``: Satzteile für „etwas da“ und „nichts da“."""
        p = self._p
        if not (
            isinstance(node, nodes.Filter)
            and node.name in ("length", "count")
            and node.node is not None
        ):
            return None
        inner = node.node
        while isinstance(inner, nodes.Filter) and inner.name == "list" and inner.node is not None:
            inner = inner.node
        if (
            isinstance(inner, nodes.Filter)
            and inner.name == "selectattr"
            and len(inner.args) == 3
            and isinstance(inner.node, nodes.Call)
            and isinstance(inner.node.node, nodes.Name)
            and inner.node.node.name == "expand"
            and len(inner.node.args) == 1
        ):
            attribute, test, wanted = (self._constant(a, variables) for a in inner.args)
            if attribute != "state" or test not in ("==", "eq", "equalto"):
                _fail()
            if not isinstance(wanted, str):
                _fail()
            group = self._group(inner.node.args[0], variables, depth)
            state = p.state_name("", wanted)
            return (
                p.t("some_are", s=group, x=state),
                p.t("none_are", s=group, x=state),
            )
        value = self._value(inner, variables, depth + 1)
        if value.kind != "var":
            _fail()
        return p.t("var_filled", s=value.nominative), p.t("var_empty", s=value.nominative)

    def _group(self, node: nodes.Node, variables: dict[str, nodes.Node], depth: int) -> str:
        """Mehrere Entitäten im Dativ."""
        p = self._p
        try:
            known = self._known(node)
        except Unsupported:
            value = self._value(node, variables, depth + 1)
            if value.kind != "var":
                _fail()
            return value.dative
        items = known if isinstance(known, (list, tuple)) else [known]
        if not items or not all(self._is_entity(x) for x in items):
            _fail()
        return p.join([p.entity(x) for x in items], "or", 4)

    def _flatten(self, node: nodes.Node, kind: type) -> list[nodes.Node]:
        if isinstance(node, kind):
            return [*self._flatten(node.left, kind), *self._flatten(node.right, kind)]
        return [node]

    def _call(
        self,
        name: str,
        node: nodes.Call,
        negate: bool,
        variables: dict[str, nodes.Node],
        depth: int,
    ) -> str:
        p = self._p
        if node.kwargs or node.dyn_args or node.dyn_kwargs:
            _fail()
        if name == "is_number" and len(node.args) == 1:
            value = self._value(node.args[0], variables, depth + 1)
            if value.kind == "state" and not value.numeric:
                return p.t("no_number" if negate else "has_number", s=p.entity(value.entity))
            _fail()
        args = [self._constant(arg, variables) for arg in node.args]
        if name == "is_state" and len(args) == 2:
            entity, wanted = args
            states = wanted if isinstance(wanted, list) else [wanted]
            if self._is_entity(entity) and states and all(isinstance(x, str) for x in states):
                return p.state_clause(entity, states, negate)
        if name == "is_state_attr" and len(args) == 3 and self._is_entity(args[0]):
            entity, attribute, wanted = args
            if isinstance(attribute, str) and not isinstance(wanted, (list, dict)):
                subject = p.t("attribute_of", a=p.tech(attribute), s=p.entity(entity))
                return p.t(
                    "attr_is_not" if negate else "attr_is",
                    s=subject,
                    x=p.plain_value(wanted),
                )
        if name == "has_value" and len(args) == 1 and self._is_entity(args[0]):
            return p.t("has_no_value" if negate else "has_value", s=p.entity(args[0]))
        _fail()

    @staticmethod
    def _is_entity(value: Any) -> bool:
        return isinstance(value, str) and re.fullmatch(r"[a-z_0-9]+\.[a-z0-9_]+", value) is not None

    def _compare(
        self,
        node: nodes.Compare,
        negate: bool,
        variables: dict[str, nodes.Node],
        depth: int,
    ) -> str:
        p = self._p
        if len(node.ops) == 2 and not negate:
            # 5 < x < 10
            first, second = node.ops
            low = nodes.Compare(node.expr, [first])
            high = nodes.Compare(first.expr, [second])
            return (
                f"{self._compare(low, False, variables, depth)} {p.t('and')} "
                f"{self._compare(high, False, variables, depth)}"
            )
        if len(node.ops) != 1:
            _fail()
        op = node.ops[0].op
        if elapsed := self._elapsed(node.expr, op, node.ops[0].expr, negate, variables):
            return elapsed
        if amount := self._amount(node.expr, variables, depth):
            limit = self._constant(node.ops[0].expr, variables)
            some = {("gt", 0): True, ("gteq", 1): True, ("ne", 0): True, ("eq", 0): False}.get(
                (op, limit)
            )
            if some is None or isinstance(limit, bool):
                _fail()
            return amount[0] if some != negate else amount[1]
        if self._path(node.expr) == ["repeat", "index"] and op in ("eq", "ne"):
            if self._constant(node.ops[0].expr, variables) == 1:
                return p.t("pass_first" if (op == "eq") != negate else "pass_later")
        if self._path(node.expr) == ["repeat", "index"]:
            return self._pass(op, self._constant(node.ops[0].expr, variables), negate)
        states = [["trigger", "from_state", "state"], ["trigger", "to_state", "state"]]
        if (
            op in ("eq", "ne")
            and sorted([self._path(node.expr) or [], self._path(node.ops[0].expr) or []]) == states
        ):
            return p.t("value_changed" if (op == "ne") != negate else "value_same")
        if op in ("eq", "ne") and node.ops[0].expr == nodes.Const(None):
            if said := self._never_ran(node.expr, (op == "eq") != negate, variables):
                return said
        left = self._value(node.expr, variables, depth + 1)
        right = self._value(node.ops[0].expr, variables, depth + 1)
        if left.kind == "const" and right.kind == "var" and op in ("in", "notin"):
            holds = (op == "in") != negate
            return p.t(
                "var_has" if holds else "var_has_not",
                s=right.nominative,
                x=p.plain_value(left.constant),
            )
        if left.kind == "const" and right.kind != "const":
            if op not in _SWAP:
                _fail()
            left, right, op = right, left, _SWAP[op]
        if left.kind == "const":
            _fail()
        if negate:
            op = _INVERT[op]
        if left.kind == "clock":
            return self._clock(left, op, right)
        if left.kind == "age":
            if right.kind != "const" or not self._is_number(right.constant):
                _fail()
            key = {
                "gt": "unchanged_more",
                "gteq": "unchanged_more",
                "lt": "unchanged_less",
                "lteq": "unchanged_less",
            }.get(op)
            if key is None:
                _fail()
            return p.t(key, s=left.nominative, n=p.number(right.constant))
        # Attribute sind auch ohne Umwandlung Zahlen, dürfen aber mit Text verglichen werden
        as_number = left.numeric and left.kind not in ("attr", "var")
        if left.kind == "var" and right.kind == "const" and op in ("eq", "ne"):
            if isinstance(right.constant, bool):
                # ``x == true`` verlangt genau „ja“, der Text „on“ genügt nicht.
                key = "attr_is" if op == "eq" else "attr_is_not"
                return p.t(key, s=left.nominative, x=p.plain_value(right.constant))
            if right.constant in ([], "", None):
                empty = "var_missing" if right.constant is None else "var_empty"
                full = "var_given" if right.constant is None else "var_filled"
                return p.t(empty if op == "eq" else full, s=left.nominative)
        if op in ("in", "notin") and right.kind == "var":
            _fail()
        if op in ("in", "notin") and isinstance(right.constant, dict):
            right.constant = list(right.constant)
        if op in ("in", "notin"):
            if right.kind != "const" or not isinstance(right.constant, list) or as_number:
                _fail()
            if left.kind == "var" and not all(isinstance(x, str) for x in right.constant):
                # ``daten in [1, [1]]`` meint zweimal dasselbe.
                flat = [x[0] if isinstance(x, list) and len(x) == 1 else x for x in right.constant]
                flat = list(dict.fromkeys(flat))
                if not flat or not all(isinstance(x, (str, int, float)) for x in flat):
                    _fail()
                shown = [p.text_value(x) for x in flat]
                if op == "notin":
                    return p.none_of("attr_is", left.nominative, shown)
                return p.t("attr_is", s=left.nominative, x=p.join(shown, "or"))
            if not right.constant or not all(isinstance(x, str) for x in right.constant):
                _fail()
            return self._matches(left, right.constant, op == "notin")
        if right.kind == "const" and isinstance(right.constant, str):
            if op not in ("eq", "ne") or as_number:
                _fail()
            return self._matches(left, [right.constant], op == "ne")
        return self._number_clause(left, op, right)

    def _number_clause(self, left: Value, op: str, right: Value) -> str:
        """Vergleich zweier Zahlen in Worten."""
        p = self._p
        # Ab hier Zahlen. Ein Vergleich von Text mit Zahl wäre in HA immer falsch: nicht schönreden.
        if not left.numeric or left.kind in ("name", "trigger_id"):
            _fail()
        subject = left.nominative
        if right.kind == "const":
            if not self._is_number(right.constant):
                _fail()
            if (
                left.kind in ("state", "attr")
                and self._is_number(left.spare)
                and left.entity not in self._guarded
            ):
                holds = {
                    "gt": left.spare > right.constant,
                    "gteq": left.spare >= right.constant,
                    "lt": left.spare < right.constant,
                    "lteq": left.spare <= right.constant,
                    "eq": left.spare == right.constant,
                    "ne": left.spare != right.constant,
                }.get(op)
                if holds:
                    # Ohne Messwert ist die Bedingung ebenfalls erfüllt, das überrascht viele.
                    plain = replace(left, spare=None)
                    clause = self._number_clause(plain, op, right)
                    return p.t("or_no_value", x=clause)
            number = right.constant
            if left.cut == "int" and op in ("gt", "lteq") and type(number) is int and number >= 0:
                # 20,7 wird zu 20 gekürzt: „über 20“ heißt dann „mindestens 21“.
                number, op = number + 1, {"gt": "gteq", "lteq": "lt"}[op]
            elif left.cut and not (
                left.cut == "int" and type(number) is int and op in ("gteq", "lt") and number > 0
            ):
                subject = p.t("v_cut" if left.cut == "int" else "v_rounded", x=left.nominative)
            nominative = dative = p.number(number)
        elif right.numeric:
            nominative, dative = right.nominative, right.dative
        else:
            _fail()
        if op == "gt":
            return p.t("above", s=subject, a=dative)
        if op == "lt":
            return p.t("below", s=subject, b=dative)
        if right.kind != "const":
            key = {
                "gteq": "at_least_like",
                "lteq": "at_most_like",
                "eq": "equal_like",
                "ne": "other_than",
            }[op]
            return p.t(key, s=subject, a=nominative)
        key = {
            "gteq": "at_least",
            "lteq": "at_most",
            "eq": "equals",
            "ne": "equals_not",
        }[op]
        return p.t(key, s=subject, a=nominative)

    # -- Vergangene Zeit ----------------------------------------------------------------------

    def _moment(self, node: nodes.Node, variables: dict[str, nodes.Node]) -> str | None:
        """Zeitpunkt aus einer Entität oder ``now``; Umrechnungen ändern daran nichts."""
        converted = False
        for _round in range(8):
            converted |= isinstance(node, (nodes.Call, nodes.Filter)) and (
                getattr(node, "name", "") or getattr(node.node, "name", "")
            ) in ("as_timestamp", "as_datetime")
            if isinstance(node, nodes.Name) and node.name in variables:
                node = variables[node.name]
            elif self._is_now(node):
                return "now"
            elif (
                isinstance(node, nodes.Call)
                and isinstance(node.node, nodes.Name)
                and node.node.name in ("as_timestamp", "as_datetime", "as_local", "float", "int")
                and node.args
            ):
                node = node.args[0]
            elif (
                isinstance(node, nodes.Call)
                and isinstance(node.node, nodes.Getattr)
                and node.node.attr == "timestamp"
            ):
                node = node.node.node
            elif (
                isinstance(node, nodes.Filter)
                and node.node is not None
                and node.name
                in ("as_timestamp", "as_datetime", "as_local", "float", "int", "default")
            ):
                node = node.node
            else:
                break
        p = self._p
        path = self._path(node)
        if path == ["this", "attributes", "last_triggered"]:
            return p.t("m_own_run")
        if (
            path
            and len(path) == 4
            and path[0] == "states"
            and path[3] in ("last_reported", "last_updated")
        ):
            return p.t(
                "m_report" if path[3] == "last_reported" else "m_update",
                x=p.entity(f"{path[1]}.{path[2]}"),
            )
        try:
            value = self._value(node, variables, 0)
        except Unsupported:
            return None
        if value.kind == "state" and value.entity.split(".")[0] in _MOMENTS:
            return p.t("m_entity", x=p.entity(value.entity))
        if value.kind == "attr" and path is None and isinstance(node, nodes.Call):
            attribute = self._constant(node.args[1], variables)
            if attribute == "timestamp" and value.entity.startswith("input_datetime."):
                return p.t("m_entity", x=p.entity(value.entity))
            if attribute == "last_triggered":
                return p.t("m_run", x=p.entity(value.entity))
            if converted:
                return p.t("m_attr", x=value.dative).replace(" in dem ", " im ")
        return None

    def _pass(self, op: str, number: Any, negate: bool) -> str:
        """``repeat.index >= 18``: der wievielte Durchgang gerade läuft."""
        if type(number) is not int:
            _fail()
        op = _INVERT[op] if negate else op
        if op in ("gt", "lteq"):
            number, op = number + 1, {"gt": "gteq", "lteq": "lt"}[op]
        key = {"eq": "pass_is", "ne": "pass_not", "gteq": "pass_from", "lt": "pass_before"}.get(op)
        return self._p.t(key, n=number) if key else _fail()

    def _length(self, node: nodes.Node, variables: dict[str, nodes.Node]) -> str | None:
        """Dauer in Worten: ``45 * 60``, ``timedelta(hours=4)`` oder ein Helfer in Sekunden."""
        p = self._p
        if (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Name)
            and node.node.name == "timedelta"
            and not node.args
        ):
            try:
                given = {k.key: self._number(k.value, variables) for k in node.kwargs}
            except Unsupported:
                return None
            return p.period(given)[0]
        try:
            return p.period(self._number(node, variables))[0]
        except Unsupported:
            pass
        try:
            value = self._value(node, variables, 0)
        except Unsupported:
            return None
        return p.t("m_seconds", x=value.short) if value.numeric and value.short else None

    def _number(self, node: nodes.Node, variables: dict[str, nodes.Node]) -> float:
        if isinstance(node, (nodes.Mul, nodes.Add, nodes.Sub, nodes.Div)):
            a, b = (self._number(x, variables) for x in (node.left, node.right))
            if isinstance(node, nodes.Div):
                return a / b if b else _fail()
            return {nodes.Mul: a * b, nodes.Add: a + b, nodes.Sub: a - b}[type(node)]
        value = self._constant(node, variables)
        return value if self._is_number(value) else _fail()

    def _elapsed(
        self,
        left: nodes.Node,
        op: str,
        right: nodes.Node,
        negate: bool,
        variables: dict[str, nodes.Node],
    ) -> str | None:
        """``now() - X > Dauer`` und ``X < now() - Dauer``."""
        if op not in ("gt", "gteq", "lt", "lteq"):
            return None
        if (
            isinstance(left, nodes.Call)
            and isinstance(left.node, nodes.Getattr)
            and left.node.attr == "total_seconds"
        ):
            left = left.node.node
        if not isinstance(left, nodes.Sub):
            if not isinstance(right, nodes.Sub) or self._moment(right.left, variables) != "now":
                return None
            # X < now() - Dauer
            start, length, op = left, right.right, _SWAP[op]
        else:
            if self._moment(left.left, variables) != "now":
                return None
            start, length = left.right, right
        since, duration = self._moment(start, variables), self._length(length, variables)
        if since in (None, "now") or duration is None:
            return None
        if negate:
            op = _INVERT[op]
        return self._p.t("m_more" if op in ("gt", "gteq") else "m_less", x=since, d=duration)

    def _matches(self, left: Value, wanted: list[str], negate: bool) -> str:
        p = self._p
        if left.kind == "state":
            return p.state_clause(left.entity, wanted, negate)
        if left.kind == "trigger_id":
            clause = p.t("trigger_was", x=p.trigger_ids(wanted))
            return p.t("not_true", x=clause) if negate else clause
        if left.kind in ("attr", "trigger", "var"):
            # Nur Zustände haben eine Übersetzung. Die Taste „off“ heißt wirklich so.
            state = left.kind == "trigger"
            names = [p.state_name("", x) if state else p.text_value(x) for x in wanted]
            if negate:
                return p.none_of("attr_is", left.nominative, names)
            return p.t("attr_is", s=left.nominative, x=p.join(names, "or"))
        _fail()

    def _clock(self, left: Value, op: str, right: Value) -> str:
        """Vergleiche mit der aktuellen Uhrzeit oder dem Datum."""
        p = self._p
        part = left.constant
        if right.kind != "const" or part == "now":
            _fail()
        wanted = right.constant
        if part == "time":
            if not isinstance(wanted, str) or not re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", wanted):
                _fail()
            if op in ("gt", "gteq"):
                return p.t("time_from", a=p.clock(wanted))
            if op in ("lt", "lteq"):
                return p.t("time_before", b=p.clock(wanted))
            _fail()
        if part == "hour":
            if not isinstance(wanted, int) or isinstance(wanted, bool):
                _fail()
            if op in ("lteq", "gt"):
                wanted, op = wanted + 1, {"lteq": "lt", "gt": "gteq"}[op]
            if not 0 <= wanted <= 24:
                _fail()
            if op == "lt":
                return p.t("time_before", b=p.clock(f"{wanted:02d}:00"))
            if op == "gteq":
                return p.t("time_from", a=p.clock(f"{wanted:02d}:00"))
            if op == "eq" and wanted < 24:
                return p.t(
                    "time_between",
                    a=p.clock(f"{wanted:02d}:00"),
                    b=p.clock(f"{(wanted + 1) % 24:02d}:00"),
                )
            _fail()
        table, first = {
            "weekday": (p.weekday_names(), 0),
            "isoweekday": (p.weekday_names(), 1),
            "month": (p.month_names(), 1),
        }[part]
        size = len(table)
        if op in ("in", "notin") and isinstance(wanted, list):
            chosen = list(wanted)
            negate = op == "notin"
        elif isinstance(wanted, int) and not isinstance(wanted, bool):
            span = range(first, first + size)
            chosen = {
                "eq": [wanted],
                "ne": [wanted],
                "lt": [x for x in span if x < wanted],
                "lteq": [x for x in span if x <= wanted],
                "gt": [x for x in span if x > wanted],
                "gteq": [x for x in span if x >= wanted],
            }.get(op, [])
            negate = op == "ne"
        else:
            _fail()
        if not chosen or not all(
            isinstance(x, int) and not isinstance(x, bool) and first <= x < first + size
            for x in chosen
        ):
            _fail()
        if part != "month" and sorted(x - first for x in chosen) == [0, 1, 2, 3, 4]:
            clause = p.t("day_range")
            return p.t("not_true", x=clause) if negate else clause
        clause = p.t(
            "month_is" if part == "month" else "day_is",
            x=p.join([table[x - first] for x in chosen], "or"),
        )
        return p.t("not_true", x=clause) if negate else clause

    # -- Werte --------------------------------------------------------------------------------

    def _describe(self, node: nodes.Node, variables: dict[str, nodes.Node], depth: int) -> str:
        """Kurzbeschreibung eines Werts für Texte und Datenfelder."""
        p = self._p
        if depth > MAX_DEPTH:
            _fail()
        if isinstance(node, nodes.CondExpr) and node.expr2 is not None:
            if (fixed := self._verdict(node.test, 0)) is not None:
                return self._describe(node.expr1 if fixed else node.expr2, variables, depth + 1)
            first = self._describe(node.expr1, variables, depth + 1)
            if isinstance(node.expr1, nodes.CondExpr) and self._verdict(node.expr1.test, 0) is None:
                first = f"({first})"  # Sonst gehört das „sonst“ scheinbar zur äußeren Wahl.
            return p.t(
                "v_choice",
                a=first,
                b=self._describe(node.expr2, variables, depth + 1),
                x=self._cond(node.test, False, variables, depth + 1),
            )
        value = self._value(node, variables, depth + 1)
        if value.kind == "const":
            return p.plain_value(value.constant)
        if not value.short:
            _fail()
        return value.short

    def _constant(self, node: nodes.Node, variables: dict[str, nodes.Node]) -> Any:
        """Fester Wert, auch aus einer Zuweisung oder als Liste."""
        if isinstance(node, nodes.Const):
            return node.value
        if (
            isinstance(node, nodes.Neg)
            and isinstance(node.node, nodes.Const)
            and self._is_number(node.node.value)
        ):
            return -node.node.value
        if isinstance(node, (nodes.List, nodes.Tuple)):
            return [self._constant(item, variables) for item in node.items]
        if isinstance(node, nodes.Name) and node.name in variables:
            rest = {k: v for k, v in variables.items() if k != node.name}
            return self._constant(variables[node.name], rest)
        if isinstance(node, (nodes.Name, nodes.Getattr)) and self._p.constants:
            return self._known(node) if self._root(node) in self._p.constants else _fail()
        _fail()

    @staticmethod
    def _root(node: nodes.Node) -> str:
        while isinstance(node, (nodes.Getattr, nodes.Getitem)):
            node = node.node
        return node.name if isinstance(node, nodes.Name) else ""

    def _variable(self, name: str) -> Value:
        """Angabe beim Aufruf oder Zwischenwert, den der Ablauf selbst gesetzt hat."""
        p = self._p
        kind, label = p.variable_names[name]
        return Value(
            "var",
            p.t(f"v_{kind}", x=label),
            p.t(f"v_{kind}_dat", x=label),
            p.t(f"v_{kind}_short", x=label),
            numeric=True,
        )

    @staticmethod
    def _is_number(value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def _state(self, entity: str) -> Value:
        p = self._p
        name = p.entity(entity)
        return Value(
            "state",
            p.t("v_state", x=name),
            p.t("v_state_dat", x=name),
            p.t("v_state_short", x=name),
            entity=entity,
        )

    def _attribute(self, entity: str, attribute: str) -> Value:
        p = self._p
        parts = {"a": p.tech(attribute), "x": p.entity(entity)}
        return Value(
            "attr",
            p.t("v_attr", **parts),
            p.t("v_attr_dat", **parts),
            p.t("v_attr_short", **parts),
            entity=entity,
            numeric=True,
        )

    def _simple(self, kind: str, key: str) -> Value:
        p = self._p
        return Value(kind, p.t(key), p.t(f"{key}_dat"), p.t(f"{key}_short"))

    @staticmethod
    def _path(node: nodes.Node) -> list[str] | None:
        """``states.light.flur.state`` als Liste, sonst ``None``."""
        parts: list[str] = []
        while True:
            if isinstance(node, nodes.Getattr):
                parts.append(node.attr)
                node = node.node
            elif (
                isinstance(node, nodes.Getitem)
                and isinstance(node.arg, nodes.Const)
                and isinstance(node.arg.value, str)
            ):
                parts.append(node.arg.value)
                node = node.node
            elif (
                isinstance(node, nodes.Call)
                and isinstance(node.node, nodes.Getattr)
                and node.node.attr == "get"
                and len(node.args) == 1
                and isinstance(node.args[0], nodes.Const)
                and isinstance(node.args[0].value, str)
            ):
                parts.append(node.args[0].value)
                node = node.node.node
            elif isinstance(node, nodes.Name):
                parts.append(node.name)
                return parts[::-1]
            else:
                return None

    def _value(self, node: nodes.Node, variables: dict[str, nodes.Node], depth: int) -> Value:
        if depth > MAX_DEPTH:
            _fail()
        if isinstance(node, (nodes.Const, nodes.List, nodes.Tuple, nodes.Neg)):
            constant = self._constant(node, variables)
            return Value("const", constant=constant, numeric=self._is_number(constant))
        if isinstance(node, nodes.Name):
            if node.name not in variables:
                if node.name in self._p.constants:
                    constant = self._p.constants[node.name]
                    return Value("const", constant=constant, numeric=self._is_number(constant))
                if node.name in self._p.variable_names:
                    return self._variable(node.name)
                _fail()
            rest = {k: v for k, v in variables.items() if k != node.name}
            return self._value(variables[node.name], rest, depth + 1)
        if (
            isinstance(node, nodes.Filter)
            and node.name in ("max", "min")
            and not node.args
            and not node.kwargs
            and isinstance(node.node, (nodes.List, nodes.Tuple))
        ):
            return self._extreme(node.name, node.node.items, variables, depth)
        if isinstance(node, nodes.Filter) and node.node is not None:
            inner = self._value(node.node, variables, depth + 1)
            if node.name == "abs" and inner.numeric and inner.kind not in ("const", "clock"):
                text = self._p.t("v_abs", x=self._enclosed(inner))
                return Value("sum", text, text, text, constant="fn", numeric=True)
            if node.name in _PASS_FILTERS:
                if node.name in ("float", "int", "round"):
                    if inner.kind in ("clock", "const", "name", "trigger_id"):
                        _fail()
                    return self._as_number(
                        inner,
                        "" if node.name == "float" else node.name,
                        self._spare_number(node.args, 0, variables)
                        if node.name != "round"
                        else None,
                    )
                return inner
            if node.name in _CASE_FILTERS and inner.kind in (
                "state",
                "attr",
                "trigger",
                "var",
            ):
                return inner
            _fail()
        if isinstance(node, (nodes.Add, nodes.Sub, nodes.Mul, nodes.Div)):
            return self._arithmetic(node, variables, depth)
        if (
            isinstance(node, nodes.Getattr)
            and node.attr in ("hour", "month")
            and isinstance(node.node, nodes.Call)
            and isinstance(node.node.node, nodes.Name)
            and node.node.node.name == "now"
        ):
            return Value("clock", constant=node.attr, numeric=True)
        if self._path(node) is None and (table := self._lookup_table(node)):
            # Nachschlagen in einer festen Liste: ``befehle[taste]``
            value = self._value(table, variables, depth + 1)
            if value.kind != "var":
                _fail()
            p = self._p
            shown = self._pairs_of(node, variables)
            return Value(
                "var",
                p.t("v_match", x=value.dative) + shown,
                p.t("v_match_dat", x=value.dative) + shown,
                p.t("v_match_short", x=value.short.strip("[]") + shown),
                constant="match",
            )
        path = self._path(node)
        if path is not None:
            return self._from_path(path)
        if isinstance(node, nodes.Call):
            return self._value_call(node, variables, depth)
        _fail()

    def _extreme(
        self, name: str, items: list[nodes.Node], variables: dict[str, nodes.Node], depth: int
    ) -> Value:
        """``[a, b] | max``."""
        p = self._p
        values = [self._value(x, variables, depth + 1) for x in items]
        if len(values) < 2 or not all(v.numeric and v.kind not in ("clock", "age") for v in values):
            _fail()
        words = [p.number(v.constant) if v.kind == "const" else self._enclosed(v) for v in values]
        text = p.t(f"v_{name}" + ("" if len(values) == 2 else "_many"), x=p.join(words))
        return Value("sum", text, text, text, constant="fn", numeric=True)

    @staticmethod
    def _enclosed(value: Value) -> str:
        """„der größere Wert von a und b“ braucht Klammern, bevor weitergerechnet wird."""
        return f"({value.short})" if value.constant == "fn" else value.short

    def _pairs_of(self, node: nodes.Node, variables: dict[str, nodes.Node]) -> str:
        """Die Liste hinter ``{"a": 1}[x]`` ausschreiben, wenn sie kurz und fest ist."""
        p = self._p
        rest = ""
        if isinstance(node, nodes.Call):
            table = node.node.node if isinstance(node.node, nodes.Getattr) else None
            rest = p.t("table_else", x=p.t("nothing"))
            if len(node.args) > 1:
                try:
                    rest = p.t(
                        "table_else", x=p.plain_value(self._constant(node.args[1], variables))
                    )
                except Unsupported:
                    rest = p.t("table_else", x=p.t("template_gap"))
                    self.partial = True
        else:
            table = node.node if isinstance(node, nodes.Getitem) else None
        if isinstance(table, nodes.Name):
            table = variables.get(table.name) or p.constants.get(table.name)
        if isinstance(table, nodes.Dict):
            try:
                pairs = [
                    (self._constant(x.key, variables), self._constant(x.value, variables))
                    for x in table.items
                ]
            except Unsupported:
                return ""
        elif isinstance(table, dict):
            pairs = list(table.items())
        else:
            return ""
        if not pairs or any(isinstance(v, (dict, list)) for _k, v in pairs):
            return ""
        if len(pairs) > 8:
            return f" ({p.t('table_long', n=len(pairs))})"
        shown = [f"{p.plain_value(k)} → {p.plain_value(v)}" for k, v in pairs]
        if rest:
            shown.append(rest)
        return f" ({', '.join(shown)})"

    @staticmethod
    def _is_now(node: nodes.Node) -> bool:
        """``now()``, auch als Text oder Zeitstempel."""
        if (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Getattr)
            and node.node.attr in ("strftime", "isoformat", "timestamp")
        ):
            node = node.node.node
        return (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Name)
            and node.node.name in ("now", "utcnow")
            and not node.args
        )

    @staticmethod
    def _lookup_table(node: nodes.Node) -> nodes.Node | None:
        """Der Schlüssel in ``x[schlüssel]`` oder ``x.get(schlüssel, …)``."""
        if isinstance(node, nodes.Getitem) and isinstance(node.arg, (nodes.Name, nodes.Getattr)):
            return node.arg if isinstance(node.node, (nodes.Name, nodes.Dict)) else None
        if (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Getattr)
            and node.node.attr == "get"
            and isinstance(node.node.node, (nodes.Name, nodes.Dict))
            and node.args
            and isinstance(node.args[0], (nodes.Name, nodes.Getattr))
        ):
            return node.args[0]
        return None

    @staticmethod
    def _as_number(value: Value, cut: str = "", spare: Any = None) -> Value:
        return Value(
            value.kind,
            value.nominative,
            value.dative,
            value.short,
            value.entity,
            value.constant,
            True,
            value.spare if spare is None else spare,
            cut or value.cut,
        )

    def _spare_number(
        self, args: list[nodes.Node], at: int, variables: dict[str, nodes.Node]
    ) -> Any:
        """Fester Ersatzwert von ``float(0)``, falls es einen gibt."""
        if len(args) <= at:
            return None
        with contextlib.suppress(Unsupported):
            value = self._constant(args[at], variables)
            return value if self._is_number(value) else None
        return None

    def _arithmetic(
        self, node: nodes.BinExpr, variables: dict[str, nodes.Node], depth: int
    ) -> Value:
        p = self._p
        if isinstance(node, nodes.Sub):
            entity = self._age(node.left, node.right)
            if entity:
                return Value("age", p.entity(entity), entity=entity, numeric=True)
        left = self._value(node.left, variables, depth + 1)
        right = self._value(node.right, variables, depth + 1)
        if not (left.numeric and right.numeric):
            _fail()
        if "age" in (left.kind, right.kind) or "clock" in (left.kind, right.kind):
            _fail()

        def word(value: Value) -> str:
            if isinstance(node, nodes.Add) and value.constant == "add":
                return value.short[1:-1]  # „a plus b plus c“ braucht keine Klammern
            return p.number(value.constant) if value.kind == "const" else self._enclosed(value)

        key = {
            nodes.Add: "v_plus",
            nodes.Sub: "v_minus",
            nodes.Mul: "v_times",
            nodes.Div: "v_by",
        }[type(node)]
        phrase = p.t(key, a=word(left), b=word(right))
        mark = "add" if isinstance(node, nodes.Add) else None
        return Value("sum", phrase, phrase, phrase, constant=mark, numeric=True)

    def _age(self, left: nodes.Node, right: nodes.Node) -> str | None:
        """``now() - states.x.y.last_changed``, auch mit ``as_timestamp``."""

        def unwrap(node: nodes.Node) -> nodes.Node:
            if (
                isinstance(node, nodes.Call)
                and isinstance(node.node, nodes.Name)
                and node.node.name == "as_timestamp"
                and len(node.args) == 1
            ):
                return node.args[0]
            return node

        start, end = unwrap(left), unwrap(right)
        if (start is left) != (end is right):
            return None
        if not (
            isinstance(start, nodes.Call)
            and isinstance(start.node, nodes.Name)
            and start.node.name == "now"
        ):
            return None
        path = self._path(end)
        if path and len(path) == 4 and path[0] == "states" and path[3] == "last_changed":
            entity = f"{path[1]}.{path[2]}"
            return entity if self._is_entity(entity) else None
        return None

    def _from_path(self, path: list[str]) -> Value:
        if path[0] == "states" and len(path) >= 4:
            entity = f"{path[1]}.{path[2]}"
            if self._is_entity(entity):
                if path[3:] == ["state"]:
                    return self._state(entity)
                if path[3] == "attributes" and len(path) == 5:
                    return self._attribute(entity, path[4])
        if path in (["trigger", "to_state", "state"], ["trigger", "to_state", "name"]):
            if path[-1] == "name":
                return self._simple("name", "v_trigger_name")
            return self._simple("trigger", "v_new_state")
        if path == ["trigger", "from_state", "state"]:
            return self._simple("trigger", "v_old_state")
        if path == ["trigger", "to_state", "attributes", "friendly_name"]:
            return self._simple("name", "v_trigger_name")
        if len(path) == 3 and path[:2] == ["repeat", "item"]:
            p, x = self._p, self._p.quote(path[2])
            return Value("var", *(p.t(f"v_item_part{end}", x=x) for end in ("", "_dat", "_short")))
        if path == ["repeat", "item"]:
            return self._simple("var", "v_item")
        if path[0] in self._p.constants:
            return Value("const", constant=self._deep(path))
        if len(path) == 2 and path[0] in self._p.variable_names:
            p = self._p
            parts = {"a": p.quote(path[1]), "x": self._variable(path[0]).dative}
            return Value(
                "var",
                p.t("v_part", **parts),
                p.t("v_part_dat", **parts),
                p.t("v_part_short", **parts),
                numeric=True,
            )
        if path[:3] == ["trigger", "event", "data"] and len(path) == 4:
            p = self._p
            x = p.quote(path[3])
            return Value(
                "var", p.t("v_event", x=x), p.t("v_event_dat", x=x), p.t("v_event_short", x=x)
            )
        if path[:3] == ["trigger", "to_state", "attributes"] and len(path) == 4:
            p, x = self._p, self._p.quote(path[3])
            return Value("var", *(p.t(f"v_new_attr{end}", x=x) for end in ("", "_dat", "_short")))
        if path[:2] == ["trigger", "payload_json"] and len(path) > 2:
            p, x = self._p, self._p.quote(path[-1])
            return Value("var", *(p.t(f"v_payload{end}", x=x) for end in ("", "_dat", "_short")))
        if path == ["trigger", "sentence"]:
            return self._simple("var", "v_sentence")
        if path == ["trigger", "entity_id"]:
            return self._simple("name", "v_trigger_entity")
        if path == ["trigger", "id"]:
            return Value("trigger_id", short=self._p.t("v_trigger_id"))
        _fail()

    def _deep(self, path: list[str]) -> Any:
        value: Any = self._p.constants[path[0]]
        for key in path[1:]:
            if not isinstance(value, dict) or key not in value:
                _fail()
            value = value[key]
        return value

    def _value_call(self, node: nodes.Call, variables: dict[str, nodes.Node], depth: int) -> Value:
        p = self._p
        if node.kwargs or node.dyn_args or node.dyn_kwargs:
            _fail()
        if isinstance(node.node, nodes.Name):
            name = node.node.name
            if name == "states" and len(node.args) == 1:
                entity = self._constant(node.args[0], variables)
                if self._is_entity(entity):
                    return self._state(entity)
            elif name == "state_attr" and len(node.args) == 2:
                entity = self._constant(node.args[0], variables)
                attribute = self._constant(node.args[1], variables)
                if self._is_entity(entity) and isinstance(attribute, str):
                    return self._attribute(entity, attribute)
            elif name == "as_timestamp" and len(node.args) == 1 and self._is_now(node.args[0]):
                return Value("clock", short=p.t("v_now_short"), constant="now")
            elif name in _PASS_CALLS and node.args:
                inner = self._value(node.args[0], variables, depth + 1)
                if inner.kind in ("state", "attr", "trigger", "sum"):
                    return self._as_number(
                        inner,
                        "int" if name == "int" else "",
                        self._spare_number(node.args, 1, variables),
                    )
            elif name in ("max", "min") and len(node.args) > 1:
                return self._extreme(name, node.args, variables, depth)
            elif name == "now" and not node.args:
                return Value("clock", short=p.t("v_now_short"), constant="now")
            _fail()
        if isinstance(node.node, nodes.Getattr) and isinstance(node.node.node, nodes.Call):
            method, inner_call = node.node.attr, node.node.node
            is_now = isinstance(inner_call.node, nodes.Name) and inner_call.node.name == "now"
            if is_now and method in ("weekday", "isoweekday") and not node.args:
                return Value("clock", constant=method, numeric=True)
            if is_now and method == "strftime" and len(node.args) == 1:
                pattern = self._constant(node.args[0], variables)
                if pattern in ("%H:%M", "%H:%M:%S"):
                    return Value("clock", short=p.t("v_now_short"), constant="time")
        if self._is_now(node):
            return Value("clock", short=p.t("v_now_short"), constant="now")
        if isinstance(node.node, nodes.Getattr) and node.node.attr == "total_seconds":
            inner = node.node.node
            if isinstance(inner, nodes.Sub):
                entity = self._age(inner.left, inner.right)
                if entity:
                    return Value("age", p.entity(entity), entity=entity, numeric=True)
        _fail()

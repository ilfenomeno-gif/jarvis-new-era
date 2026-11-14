"""Interpret a small, bounded numeric subset of Python without executing Python code."""
from __future__ import annotations

import ast
import math
import operator
import random
import sys
import traceback
from pathlib import Path

_LIMIT = 10 ** 100
_MATH = {
    name: getattr(math, name)
    for name in ("sin", "cos", "tan", "sqrt", "log", "log10", "exp", "fabs", "hypot")
}
_RANDOM = {"random": random.random, "uniform": random.uniform, "randint": random.randint}
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_COMPARISONS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}


class Rejected(ValueError):
    pass


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


def _number(value):
    if type(value) not in (int, float, bool) or abs(value) > _LIMIT:
        raise Rejected("valore numerico fuori limite")
    if isinstance(value, float) and not math.isfinite(value):
        raise Rejected("valore numerico non finito")
    return value


def interpret(code: str) -> None:
    tree = ast.parse(code)
    if sum(1 for _ in ast.walk(tree)) > 200:
        raise Rejected("programma troppo grande")
    variables: dict[str, int | float] = {}
    imports: dict[str, str] = {}
    imported_names: dict[str, object] = {}
    steps = 0
    output_chars = 0

    def expression(node):
        if isinstance(node, ast.Constant):
            return _number(node.value)
        if isinstance(node, ast.Name) and node.id in variables:
            return variables[node.id]
        if isinstance(node, ast.Name) and node.id in imported_names:
            return _number(imported_names[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _number(_OPS[type(node.op)](expression(node.left), expression(node.right)))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            base, exponent = expression(node.left), expression(node.right)
            if abs(base) > 10 ** 10 or abs(exponent) > 100:
                raise Rejected("potenza fuori limite")
            return _number(operator.pow(base, exponent))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _number(_UNARY[type(node.op)](expression(node.operand)))
        if (isinstance(node, (ast.Compare, ast.BoolOp))
                or isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)):
            return condition(node)
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and imports.get(node.value.id) == "math" and node.attr in ("pi", "e", "tau")):
            return getattr(math, node.attr)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if isinstance(owner, ast.Name) and owner.id in imports and not node.keywords:
                functions = _MATH if imports[owner.id] == "math" else _RANDOM
                function = functions.get(node.func.attr)
                if function is not None:
                    args = [expression(arg) for arg in node.args]
                    return _number(function(*args))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            function = imported_names.get(node.func.id)
            if callable(function):
                return _number(function(*(expression(arg) for arg in node.args)))
        raise Rejected("operazione non consentita")

    def condition(node):
        if isinstance(node, ast.Compare) and all(type(op) in _COMPARISONS for op in node.ops):
            left = expression(node.left)
            for operation, comparator in zip(node.ops, node.comparators, strict=True):
                right = expression(comparator)
                if not _COMPARISONS[type(operation)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            values = (condition(value) for value in node.values)
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not condition(node.operand)
        return bool(expression(node))

    def assign(target, value):
        if (not isinstance(target, ast.Name) or target.id.startswith("_")
                or target.id in ("math", "random", "print", "range")
                or target.id in imports or target.id in imported_names):
            raise Rejected("assegnazione non consentita")
        variables[target.id] = _number(value)

    def execute(statement, loop_depth=0):
        nonlocal steps, output_chars
        steps += 1
        if steps > 10000:
            raise Rejected("limite di operazioni superato")
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                name = alias.asname or alias.name
                if (alias.name not in ("math", "random") or name.startswith("_")
                        or name in ("print", "range") or name in variables or name in imported_names):
                    raise Rejected("import non consentito")
                imports[name] = alias.name
        elif isinstance(statement, ast.ImportFrom):
            module = statement.module
            if statement.level or module not in ("math", "random"):
                raise Rejected("import non consentito")
            available = {**_MATH, "pi": math.pi, "e": math.e, "tau": math.tau} if module == "math" else _RANDOM
            for alias in statement.names:
                name = alias.asname or alias.name
                if (alias.name not in available or name.startswith("_") or name in ("print", "range")
                        or name in variables or name in imports):
                    raise Rejected("import non consentito")
                imported_names[name] = available[alias.name]
        elif isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            assign(statement.targets[0], expression(statement.value))
        elif isinstance(statement, ast.If):
            for child in statement.body if condition(statement.test) else statement.orelse:
                execute(child, loop_depth)
        elif isinstance(statement, ast.For):
            iterator = statement.iter
            if (not isinstance(iterator, ast.Call) or not isinstance(iterator.func, ast.Name)
                    or iterator.func.id != "range" or iterator.keywords):
                raise Rejected("ciclo non consentito")
            args = [expression(arg) for arg in iterator.args]
            if not 1 <= len(args) <= 3 or any(type(arg) is not int or abs(arg) > 10000 for arg in args):
                raise Rejected("intervallo fuori limite")
            sequence = range(*args)
            if len(sequence) > 10000:
                raise Rejected("intervallo fuori limite")
            try:
                for value in sequence:
                    assign(statement.target, value)
                    try:
                        for child in statement.body:
                            execute(child, loop_depth + 1)
                    except _Continue:
                        continue
            except _Break:
                pass
            else:
                for child in statement.orelse:
                    execute(child, loop_depth)
        elif isinstance(statement, ast.Break) and loop_depth:
            raise _Break()
        elif isinstance(statement, ast.Continue) and loop_depth:
            raise _Continue()
        elif (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
              and isinstance(statement.value.func, ast.Name) and statement.value.func.id == "print"
              and not statement.value.keywords):
            values = []
            for argument in statement.value.args:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    if len(argument.value) > 512:
                        raise Rejected("testo troppo lungo")
                    values.append(argument.value)
                else:
                    values.append(expression(argument))
            text = " ".join(map(str, values))
            output_chars += len(text) + 1
            if output_chars > 32768:
                raise Rejected("output troppo grande")
            print(text)
        else:
            raise Rejected("istruzione non consentita")

    for statement in tree.body:
        execute(statement)


def main() -> int:
    try:
        path = Path(sys.argv[1])
        interpret(path.read_text(encoding="utf-8"))
    except Rejected as exc:
        print(f"Codice rifiutato per motivi di sicurezza: {exc}", file=sys.stderr)
        return 2
    except SyntaxError as exc:
        traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
        return 1
    except (ValueError, ArithmeticError, TypeError, OSError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

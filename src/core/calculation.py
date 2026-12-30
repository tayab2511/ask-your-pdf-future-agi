import ast
import operator
import re
from decimal import Decimal, DecimalException, localcontext


CALCULATION = re.compile(r"(?im)^CALC:\s*([^\n\[\]]{1,120})\s*(\[[0-9, \t]+\])[ \t]*$")
OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub,
              ast.Mult: operator.mul, ast.Div: operator.truediv}
NUMBERS = re.compile(r"(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\d|\.\d)")


def verify_calculation(expression, excerpts):
    """Evaluate bounded basic arithmetic whose numeric operands occur in cited excerpts."""
    if not re.fullmatch(r"[0-9.()+*/ \t-]{1,120}", expression):
        raise ValueError("Unsupported arithmetic.")
    values = {Decimal(value.replace(",", "")) for text in excerpts for value in NUMBERS.findall(text)}
    values |= {-value for value in values}

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            literal = Decimal(ast.get_source_segment(expression, node))
            if literal not in values:
                raise ValueError("Operand missing from cited evidence.")
            return literal
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = evaluate(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](evaluate(node.left), evaluate(node.right))
        raise ValueError("Unsupported arithmetic.")

    try:
        expression = expression.strip()
        tree = ast.parse(expression, mode="eval")
        with localcontext() as context:
            context.prec = 20
            result = evaluate(tree.body)
        if not result.is_finite() or abs(result) > Decimal("1e30"):
            raise ValueError("Result out of range.")
        return str(result.normalize()) if abs(result) < Decimal("1e-12") and result else format(result.normalize(), "f")
    except (SyntaxError, DecimalException, RecursionError) as error:
        raise ValueError("Could not verify the arithmetic.") from error

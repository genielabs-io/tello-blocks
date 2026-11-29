"""Validation and execution of finite Tello block programs."""
import json
import math
import operator
from pathlib import Path
import re

SPEC_PATH = Path(__file__).with_name("blocks.json")
SPEC = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
BLOCKS = SPEC["blocks"]
CAMERA = {"stream_on", "stream_off", "photo", "record_start", "record_stop", "qr", "shape"}
VISION = {"qr", "shape"}
MAX_BLOCKS = 96
MAX_STEPS = 240
MAX_DEPTH = 7
NAME = re.compile(r"[^\W\d]\w{0,23}", re.UNICODE)
COMPARATORS = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt,
               "lte": operator.le, "eq": operator.eq, "ne": operator.ne}
ARITHMETIC = {"add": operator.add, "sub": operator.sub, "mul": operator.mul,
              "div": operator.truediv, "mod": operator.mod}


def validate_mission(blocks):
    count = 0
    definitions = {}
    calls = set()
    operations = set()

    def integer(value, low, high, label):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{label}: {low}~{high} 사이의 정수를 입력하세요.")

    def visit(rows, depth=0, inside_loop=False):
        nonlocal count
        if not isinstance(rows, list) or depth > MAX_DEPTH:
            raise ValueError("블록 구조가 올바르지 않거나 중첩이 너무 깊습니다.")
        for index, block in enumerate(rows):
            count += 1
            if count > MAX_BLOCKS or not isinstance(block, dict):
                raise ValueError(f"유효한 블록을 최대 {MAX_BLOCKS}개까지 사용할 수 있습니다.")
            op = block.get("op")
            if not isinstance(op, str) or op not in BLOCKS:
                raise ValueError("알 수 없는 블록이 있습니다.")
            spec = BLOCKS[op]
            operations.add(op)
            if op in {"takeoff", "land"} and (depth or index != (0 if op == "takeoff" else len(rows) - 1)):
                raise ValueError("이륙과 착륙은 각각 프로그램의 첫 블록과 마지막 블록이어야 합니다.")
            if op == "define" and depth:
                raise ValueError("함수 정의는 프로그램의 바깥쪽에 배치하세요.")
            if op == "break" and not inside_loop:
                raise ValueError("반복에서 나오기 블록은 반복 안에서 사용하세요.")
            if "value" in spec:
                integer(block.get("value"), *spec["value"][:2], spec["label"])
            fields = block.get("fields", {})
            if not isinstance(fields, dict):
                raise ValueError("블록 설정을 읽을 수 없습니다.")
            for key, field in spec.get("fields", {}).items():
                value = fields.get(key)
                if "number" in field:
                    integer(value, *field["number"][:2], field["label"])
                elif "choices" in field or "sensor" in field:
                    if not isinstance(value, str) or value not in field.get("choices", SPEC["sensors"]):
                        raise ValueError(f"{field['label']} 항목을 선택하세요.")
                elif "name" in field:
                    if not isinstance(value, str) or not NAME.fullmatch(value):
                        raise ValueError("변수·함수 이름은 문자로 시작하고 24자 이하로 입력하세요.")
                elif not isinstance(value, str) or len(value) > 200:
                    raise ValueError("블록의 값은 문자열 200자 이하로 입력하세요.")
            if op == "define":
                name = fields["name"]
                if name in definitions:
                    raise ValueError(f"함수 {name}이 중복됩니다.")
                definitions[name] = block.get("body")
            if op == "call":
                calls.add(fields["name"])
            if op == "go" and max(abs(fields[axis]) for axis in "xyz") < 20:
                raise ValueError("XYZ 이동은 적어도 한 축의 이동 거리가 20cm 이상이어야 합니다.")
            if op == "curve":
                path = [[fields[axis + suffix] for axis in "xyz"] for suffix in ("1", "2")]
                if any(max(map(abs, point)) < 20 for point in path):
                    raise ValueError("곡선의 각 지점은 적어도 한 축에서 20cm 이상 떨어져야 합니다.")
                if not 50 <= curve_radius(*path) <= 1000:
                    raise ValueError("곡선 반지름은 50~1,000cm여야 합니다. 세 점을 일직선 밖에 배치하세요.")
            for branch in spec.get("children", {}):
                visit(block.get(branch), depth + 1, inside_loop or op in {"repeat", "while"})

    if not isinstance(blocks, list) or len(blocks) < 2:
        raise ValueError("이륙과 착륙 블록을 배치하세요.")
    if (not isinstance(blocks[0], dict) or blocks[0].get("op") != "takeoff"
            or not isinstance(blocks[-1], dict) or blocks[-1].get("op") != "land"):
        raise ValueError("첫 블록은 이륙, 마지막 블록은 착륙이어야 합니다.")
    visit(blocks)
    missing = calls - definitions.keys()
    if missing:
        raise ValueError("정의되지 않은 함수: " + ", ".join(sorted(missing)))
    return definitions, operations


def curve_radius(a, b):
    cross = [a[(i + 1) % 3] * b[(i + 2) % 3] - a[(i + 2) % 3] * b[(i + 1) % 3]
             for i in range(3)]
    area2 = math.hypot(*cross)
    return math.hypot(*a) * math.hypot(*b) * math.dist(a, b) / (2 * area2) if area2 else math.inf


class Halt(Exception):
    """User stopped the program or the browser stopped checking in."""


class BreakLoop(Exception):
    pass


class Mission:
    def __init__(self, definitions):
        self.definitions = definitions
        self.variables = {}
        self.steps = 0
        self.calls = []

    def value(self, text):
        if text.startswith("$"):
            name = text[1:]
            if name not in self.variables:
                raise RuntimeError(f"변수 {name}의 값을 먼저 정하세요.")
            return self.variables[name]
        if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", text):
            number = float(text)
            if math.isfinite(number):
                return number
        return text

    def condition(self, fields):
        left = self.value("$" + fields["name"])
        right = self.value(fields["operand"])
        try:
            return COMPARATORS[fields["compare"]](left, right)
        except TypeError as exc:
            raise RuntimeError("조건에서 비교하는 두 값의 유형을 확인하세요.") from exc

    def execute(self, blocks, perform, visit, should_stop, prefix=()):
        for index, block in enumerate(blocks):
            if should_stop():
                raise Halt
            self.steps += 1
            if self.steps > MAX_STEPS:
                raise RuntimeError("프로그램 실행 한도를 넘었습니다. 반복 횟수를 줄이세요.")
            path = (*prefix, index)
            op = block["op"]
            fields = block.get("fields", {})
            visit(path)
            if op == "define":
                continue
            if op in {"repeat", "while"}:
                for _ in range(block["value"]):
                    if should_stop():
                        raise Halt
                    if op == "while" and not self.condition(fields):
                        break
                    try:
                        self.execute(block["body"], perform, visit, should_stop, (*path, "body"))
                    except BreakLoop:
                        break
            elif op == "if":
                branch = "body" if self.condition(fields) else "otherwise"
                self.execute(block[branch], perform, visit, should_stop, (*path, branch))
            elif op == "break":
                raise BreakLoop
            elif op == "call":
                name = fields["name"]
                if name in self.calls or len(self.calls) >= MAX_DEPTH:
                    raise RuntimeError("함수의 재귀 호출은 사용할 수 없습니다.")
                self.calls.append(name)
                try:
                    # Keep the call block highlighted while executing its function.
                    self.execute(self.definitions[name], perform, lambda _: visit(path), should_stop)
                finally:
                    self.calls.pop()
            elif op == "set":
                self.variables[fields["name"]] = self.value(fields["operand"])
            elif op == "calculate":
                try:
                    result = ARITHMETIC[fields["operator"]](self.value(fields["left"]), self.value(fields["right"]))
                    if type(result) not in (int, float) or not math.isfinite(result):
                        raise TypeError
                except (TypeError, ZeroDivisionError) as exc:
                    raise RuntimeError("연산에는 유한한 숫자를 사용하세요. 0으로 나눌 수 없습니다.") from exc
                self.variables[fields["name"]] = result
            elif op == "log":
                perform(block, self.value(fields["operand"]))
            elif op in {"sensor", "qr", "shape"}:
                self.variables[fields["name"]] = perform(block, None)
            else:
                perform(block, None)


def sdk_command(block):
    op = block["op"]
    fields = block.get("fields", {})
    if op == "flip":
        return "flip " + fields["direction"]
    if op == "rc":
        return " ".join(["rc", *(str(fields[key]) for key in ("roll", "pitch", "throttle", "yaw"))])
    if op in {"go", "curve"}:
        keys = ("x", "y", "z", "speed") if op == "go" else ("x1", "y1", "z1", "x2", "y2", "z2", "speed")
        return " ".join([op, *(str(fields[key]) for key in keys)])
    return op if "value" not in block else f"{op} {block['value']}"

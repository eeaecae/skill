#!/usr/bin/env python3
"""Analyze common powder-XRD files and create a publication-ready SVG plot.

The script intentionally uses only the Python standard library so that it can
run in minimal data-analysis environments.
"""

from __future__ import annotations

import argparse
import csv
import glob
import html
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Iterable, Sequence


FLOAT_PATTERN = r"[+-]?(?:(?:\d+(?:\.\d*)?)|(?:\.\d+))(?:[EeDd][+-]?\d+)?"
FLOAT_RE = re.compile(rf"^{FLOAT_PATTERN}$")
NUMBER_RE = re.compile(FLOAT_PATTERN)


def parse_float(value: str) -> float:
    """Parse decimal/scientific notation, including Fortran D exponents."""
    number = float(value.strip().replace("D", "E").replace("d", "e"))
    if not math.isfinite(number):
        raise ValueError(f"non-finite value: {value!r}")
    return number


def is_number(value: str) -> bool:
    return bool(FLOAT_RE.fullmatch(value.strip()))


@dataclass
class Pattern:
    name: str
    source: Path
    x: list[float]
    raw: list[float]
    smooth: list[float] = None
    baseline: list[float] = None
    corrected: list[float] = None
    scale: float = 1.0
    plot_min: float = 0.0
    offset: float = 0.0
    peaks: list[dict] = None


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("could not decode the file as text")


def split_row(line: str) -> list[str]:
    stripped = line.strip()
    if not stripped:
        return []
    delimiter = "\t" if "\t" in stripped else None
    if delimiter is None and "," in stripped:
        delimiter = ","
    if delimiter is None and ";" in stripped:
        delimiter = ";"
    if delimiter is None:
        return re.split(r"\s+", stripped)
    return [cell.strip() for cell in stripped.split(delimiter)]


def parse_numeric_row(line: str) -> tuple[list[str], list[float | None]] | None:
    stripped = line.strip()
    if not stripped or stripped[0] in "#!":
        return None
    if stripped.startswith("//"):
        return None
    cells = split_row(stripped)
    if len(cells) < 2:
        return None
    values: list[float | None] = []
    for cell in cells:
        try:
            values.append(parse_float(cell) if is_number(cell) else None)
        except ValueError:
            values.append(None)
    if sum(value is not None for value in values) < 2:
        return None
    return cells, values


def resolve_column(spec: str | None, lines: Sequence[str]) -> int | None:
    if spec is None:
        return None
    if spec.lstrip("+-").isdigit():
        index = int(spec)
        if index < 0:
            raise ValueError("column indices must be zero or greater")
        return index

    wanted = spec.strip().casefold()
    for line in lines[:300]:
        cells = split_row(line)
        for index, cell in enumerate(cells):
            if cell.strip().casefold() == wanted:
                return index
    raise ValueError(
        f"column name {spec!r} was not found in the first 300 lines; "
        "use a zero-based column index instead"
    )


def choose_xy_columns(
    rows: Sequence[tuple[int, list[str], list[float | None]]],
    x_column: int | None,
    y_column: int | None,
) -> tuple[int, int]:
    if x_column is not None or y_column is not None:
        if x_column is None or y_column is None:
            raise ValueError("specify both --x-column and --y-column")
        if x_column == y_column:
            raise ValueError("--x-column and --y-column must differ")
        return x_column, y_column

    width = max(len(values) for _, _, values in rows)
    if width < 2:
        raise ValueError("fewer than two columns were found")

    best: tuple[float, int, int] | None = None
    for xi in range(width):
        for yi in range(width):
            if xi == yi:
                continue
            pairs = [
                (values[xi], values[yi])
                for _, _, values in rows
                if xi < len(values)
                and yi < len(values)
                and values[xi] is not None
                and values[yi] is not None
            ]
            if len(pairs) < 3:
                continue
            xs = [float(x) for x, _ in pairs]
            ys = [float(y) for _, y in pairs]
            increases = sum(b > a for a, b in zip(xs, xs[1:]))
            decreases = sum(b < a for a, b in zip(xs, xs[1:]))
            monotonic = max(increases, decreases) / max(1, len(xs) - 1)
            x_span = max(xs) - min(xs)
            y_span = max(ys) - min(ys)
            angle_like = (
                1.0
                if -20.0 <= min(xs) and max(xs) <= 180.0 and 0.5 <= x_span <= 180.0
                else 0.25
            )
            spread = y_span / (abs(median(ys)) + 1e-12)
            score = (
                4.0 * monotonic
                + angle_like
                + min(1.0, spread)
                + (0.2 if abs(yi - xi) == 1 else 0.0)
                + (0.15 if xi == 0 else 0.0)
            )
            candidate = (score, xi, yi)
            if best is None or candidate > best:
                best = candidate

    if best is None:
        raise ValueError(
            "could not infer numeric x/y columns; inspect the file and use "
            "--x-column/--y-column"
        )
    return best[1], best[2]


def text_series(
    path: Path,
    x_column: int | str | None = None,
    y_column: int | str | None = None,
) -> tuple[list[float], list[float]]:
    lines = decode_text(path.read_bytes()).splitlines()
    x_column = resolve_column(str(x_column) if x_column is not None else None, lines)
    y_column = resolve_column(str(y_column) if y_column is not None else None, lines)

    numeric_rows: list[tuple[int, list[str], list[float | None]]] = []
    for line_number, line in enumerate(lines):
        parsed = parse_numeric_row(line)
        if parsed is not None:
            numeric_rows.append((line_number, parsed[0], parsed[1]))

    if len(numeric_rows) < 3:
        raise ValueError(
            "no tabular numeric block with at least three rows was found; "
            "export the spectrum as CSV/TXT with two numeric columns"
        )

    groups: list[list[tuple[int, list[str], list[float | None]]]] = []
    for row in numeric_rows:
        if not groups or row[0] - groups[-1][-1][0] > 3:
            groups.append([])
        groups[-1].append(row)
    rows = max(groups, key=len)

    xi, yi = choose_xy_columns(rows, x_column, y_column)
    x_values: list[float] = []
    y_values: list[float] = []
    for _, _, values in rows:
        if xi >= len(values) or yi >= len(values):
            continue
        x = values[xi]
        y = values[yi]
        if x is None or y is None:
            continue
        x_values.append(float(x))
        y_values.append(float(y))

    if len(x_values) < 3:
        raise ValueError(
            "the selected columns do not contain enough complete numeric rows"
        )
    return x_values, y_values


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].casefold()


def xml_numbers(element: ET.Element) -> list[float]:
    return [
        parse_float(token)
        for token in NUMBER_RE.findall(element.text or "")
        if token.strip()
    ]


def xrdml_series(path: Path) -> tuple[list[float], list[float]]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ValueError(f"invalid XRDML/XML: {exc}") from exc

    all_x: list[float] = []
    all_y: list[float] = []
    data_point_nodes = [
        node for node in root.iter() if local_name(node.tag) == "datapoints"
    ]
    if not data_point_nodes:
        data_point_nodes = [root]

    for data_node in data_point_nodes:
        position_nodes = [
            node
            for node in data_node.iter()
            if local_name(node.tag) in {"positions", "position"}
        ]
        intensity_nodes = [
            node
            for node in data_node.iter()
            if local_name(node.tag) in {"counts", "intensities", "intensity"}
        ]
        if not position_nodes or not intensity_nodes:
            continue

        position_node = next(
            (
                node
                for node in position_nodes
                if "2theta" in node.attrib.get("axis", "").casefold().replace(" ", "")
            ),
            position_nodes[0],
        )
        xs = xml_numbers(position_node)
        ys = xml_numbers(intensity_nodes[0])
        if len(xs) == len(ys) and xs:
            all_x.extend(xs)
            all_y.extend(ys)

    if not all_x:
        raise ValueError(
            "XRDML parsing found no matching 2Theta positions and intensity arrays"
        )
    return all_x, all_y


def read_spectrum(
    path: Path,
    x_column: int | str | None = None,
    y_column: int | str | None = None,
) -> tuple[list[float], list[float]]:
    if path.suffix.casefold() in {".xrdml", ".xml"}:
        return xrdml_series(path)
    return text_series(path, x_column=x_column, y_column=y_column)


def clean_series(
    x_values: Sequence[float], y_values: Sequence[float]
) -> tuple[list[float], list[float]]:
    if len(x_values) != len(y_values):
        raise ValueError("x and y arrays have different lengths")
    pairs = sorted(
        (float(x), float(y))
        for x, y in zip(x_values, y_values)
        if math.isfinite(x) and math.isfinite(y)
    )
    if len(pairs) < 5:
        raise ValueError("at least five finite data points are required")
    if len({x for x, _ in pairs}) < 5:
        raise ValueError("the x axis has fewer than five unique values")
    return [x for x, _ in pairs], [y for _, y in pairs]


def solve_linear_system(
    matrix: Sequence[Sequence[float]], vector: Sequence[float]
) -> list[float]:
    size = len(vector)
    augmented = [
        [float(value) for value in matrix[row]] + [float(vector[row])]
        for row in range(size)
    ]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-14:
            raise ValueError("singular matrix")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor:
                augmented[row] = [
                    value - factor * pivot_value
                    for value, pivot_value in zip(augmented[row], augmented[column])
                ]
    return [augmented[row][-1] for row in range(size)]


def savgol_coefficients(window: int, order: int) -> list[float]:
    half = window // 2
    offsets = list(range(-half, half + 1))
    design = [[float(offset) ** power for power in range(order + 1)] for offset in offsets]
    normal = [
        [
            sum(row[left] * row[right] for row in design)
            for right in range(order + 1)
        ]
        for left in range(order + 1)
    ]
    unit = [1.0] + [0.0] * order
    inverse_first_row = solve_linear_system(normal, unit)
    return [
        sum(inverse_first_row[power] * row[power] for power in range(order + 1))
        for row in design
    ]


def reflected_index(index: int, length: int) -> int:
    if length <= 1:
        return 0
    period = 2 * (length - 1)
    position = index % period
    return position if position < length else period - position


def smooth_spectrum(
    values: Sequence[float], window: int, order: int = 3
) -> list[float]:
    if window <= 1 or len(values) < 5:
        return list(values)
    if window % 2 == 0:
        window += 1
    if window > len(values):
        window = len(values) if len(values) % 2 == 1 else len(values) - 1
    if window < 3:
        return list(values)
    order = min(order, window - 1)
    coefficients = savgol_coefficients(window, order)
    half = window // 2
    result: list[float] = []
    for center in range(len(values)):
        result.append(
            sum(
                coefficient
                * values[reflected_index(center + offset, len(values))]
                for offset, coefficient in zip(range(-half, half + 1), coefficients)
            )
        )
    return result


def linear_baseline(values: Sequence[float]) -> list[float]:
    start = values[0]
    end = values[-1]
    denominator = max(1, len(values) - 1)
    return [
        start + (end - start) * index / denominator
        for index in range(len(values))
    ]


def snip_baseline(
    values: Sequence[float], iterations: int
) -> list[float]:
    if len(values) < 9 or iterations <= 0:
        return [0.0] * len(values)
    radius = min(iterations, max(1, (len(values) - 2) // 4))
    shift = max(0.0, 1.0 - min(values))
    working = [
        math.log(math.log(math.sqrt(value + shift + 1.0) + 1.0) + 1.0)
        for value in values
    ]
    for half_width in range(radius, 0, -1):
        previous = list(working)
        for index in range(half_width, len(working) - half_width):
            midpoint = (previous[index - half_width] + previous[index + half_width]) / 2
            working[index] = min(previous[index], midpoint)
    baseline = [
        (math.exp(math.exp(value) - 1.0) - 1.0) ** 2 - 1.0 - shift
        for value in working
    ]
    return [max(0.0, value) for value in baseline]


def detect_peaks(
    x_values: Sequence[float],
    y_values: Sequence[float],
    prominence_fraction: float,
    min_height_fraction: float,
    min_distance_degrees: float,
    max_peaks: int,
) -> list[dict]:
    maximum = max(y_values)
    if maximum <= 0:
        return []
    differences = [
        abs(b - a) for a, b in zip(x_values, x_values[1:]) if b != a
    ]
    spacing = median(differences) if differences else 0.02
    min_distance_points = max(1, int(math.ceil(min_distance_degrees / spacing)))
    prominence_floor = prominence_fraction * maximum
    height_floor = min_height_fraction * maximum

    candidates: list[tuple[float, int, float]] = []
    for index in range(1, len(y_values) - 1):
        if y_values[index] < height_floor:
            continue
        if not (y_values[index] > y_values[index - 1] and y_values[index] >= y_values[index + 1]):
            continue

        left_minimum = y_values[index]
        cursor = index - 1
        while cursor >= 0 and y_values[cursor] <= y_values[index]:
            left_minimum = min(left_minimum, y_values[cursor])
            cursor -= 1
        right_minimum = y_values[index]
        cursor = index + 1
        while cursor < len(y_values) and y_values[cursor] <= y_values[index]:
            right_minimum = min(right_minimum, y_values[cursor])
            cursor += 1
        prominence = y_values[index] - max(left_minimum, right_minimum)
        if prominence >= prominence_floor:
            candidates.append((prominence, index, y_values[index]))

    selected: list[tuple[float, int, float]] = []
    for candidate in sorted(candidates, reverse=True):
        index = candidate[1]
        if all(abs(index - existing[1]) >= min_distance_points for existing in selected):
            selected.append(candidate)
        if len(selected) >= max_peaks:
            break
    return [
        {"index": index, "x": x_values[index], "height": height, "prominence": prominence}
        for prominence, index, height in sorted(selected, key=lambda row: row[1])
    ]


def half_maximum_crossing(
    x_values: Sequence[float],
    y_values: Sequence[float],
    peak_index: int,
    direction: int,
) -> float | None:
    half_height = y_values[peak_index] / 2
    cursor = peak_index
    while 0 <= cursor + direction < len(y_values):
        next_index = cursor + direction
        if y_values[next_index] <= half_height:
            y0 = y_values[cursor]
            y1 = y_values[next_index]
            if y0 == y1:
                return x_values[next_index]
            fraction = (half_height - y0) / (y1 - y0)
            return x_values[cursor] + fraction * (x_values[next_index] - x_values[cursor])
        cursor = next_index
    return None


def enrich_peaks(
    x_values: Sequence[float],
    y_values: Sequence[float],
    peaks: list[dict],
    wavelength: float,
    scherrer_k: float,
) -> list[dict]:
    maximum = max(peak["height"] for peak in peaks) if peaks else 1.0
    result: list[dict] = []
    for peak_number, peak in enumerate(peaks, start=1):
        peak_index = peak["index"]
        left = half_maximum_crossing(x_values, y_values, peak_index, -1)
        right = half_maximum_crossing(x_values, y_values, peak_index, 1)
        fwhm = right - left if left is not None and right is not None else None
        theta = math.radians(peak["x"] / 2)
        sine = math.sin(theta)
        d_spacing = wavelength / (2 * sine) if sine > 0 else None
        crystallite_size = None
        if fwhm is not None and fwhm > 0 and d_spacing is not None:
            beta = math.radians(fwhm)
            denominator = beta * math.cos(theta)
            if denominator > 0:
                crystallite_size = scherrer_k * wavelength / denominator
        result.append(
            {
                **peak,
                "peak_number": peak_number,
                "relative_intensity": 100.0 * peak["height"] / maximum,
                "fwhm_deg": fwhm,
                "d_spacing_angstrom": d_spacing,
                "apparent_crystallite_size_nm": crystallite_size,
            }
        )
    return result


def preprocess_pattern(
    pattern: Pattern,
    args: argparse.Namespace,
) -> None:
    pattern.smooth = smooth_spectrum(
        pattern.raw, args.smooth_window, args.smooth_order
    )
    if args.baseline == "none":
        pattern.baseline = [0.0] * len(pattern.smooth)
    elif args.baseline == "linear":
        pattern.baseline = linear_baseline(pattern.smooth)
    else:
        pattern.baseline = snip_baseline(pattern.smooth, args.snip_iterations)

    corrected = [
        smooth - baseline
        for smooth, baseline in zip(pattern.smooth, pattern.baseline)
    ]
    if not args.keep_negative:
        corrected = [max(0.0, value) for value in corrected]
    pattern.corrected = corrected

    corrected_max = max(corrected) if corrected else 0.0
    if corrected_max <= 0:
        corrected_max = max(pattern.smooth) if pattern.smooth else 1.0
    if args.normalize == "max":
        pattern.scale = 1.0 / corrected_max if corrected_max else 1.0
        pattern.plot_min = 0.0
    elif args.normalize == "minmax":
        low = min(corrected)
        span = corrected_max - low
        pattern.scale = 1.0 / span if span > 0 else 1.0
        pattern.plot_min = low
    else:
        pattern.scale = 1.0
        pattern.plot_min = 0.0

    peaks = detect_peaks(
        pattern.x,
        corrected,
        args.peak_prominence,
        args.min_peak_height,
        args.min_peak_distance,
        args.max_peaks,
    )
    pattern.peaks = enrich_peaks(
        pattern.x, corrected, peaks, args.wavelength, args.scherrer_k
    )


def nice_ticks(lower: float, upper: float, target: int = 8) -> list[float]:
    if not math.isfinite(lower) or not math.isfinite(upper):
        return []
    if upper <= lower:
        upper = lower + 1.0
    raw_step = (upper - lower) / max(1, target)
    exponent = math.floor(math.log10(raw_step))
    magnitude = 10.0**exponent
    fraction = raw_step / magnitude
    if fraction <= 1.0:
        nice_fraction = 1.0
    elif fraction <= 2.0:
        nice_fraction = 2.0
    elif fraction <= 2.5:
        nice_fraction = 2.5
    elif fraction <= 5.0:
        nice_fraction = 5.0
    else:
        nice_fraction = 10.0
    step = nice_fraction * magnitude
    start = math.ceil(lower / step - 1e-12) * step
    ticks: list[float] = []
    value = start
    while value <= upper + step * 1e-8:
        ticks.append(0.0 if abs(value) < step * 1e-10 else value)
        value += step
    return ticks


def format_number(value: float) -> str:
    if abs(value) >= 10000 or (value and abs(value) < 0.001):
        return f"{value:.2e}"
    return f"{value:.4g}"


def svg_points(
    x_values: Sequence[float],
    y_values: Sequence[float],
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    left: float,
    top: float,
    width: float,
    height: float,
) -> str:
    x_span = x_max - x_min or 1.0
    y_span = y_max - y_min or 1.0
    return " ".join(
        f"{left + (x - x_min) / x_span * width:.2f},"
        f"{top + height - (y - y_min) / y_span * height:.2f}"
        for x, y in zip(x_values, y_values)
    )


def downsample_curve(
    x_values: Sequence[float], y_values: Sequence[float], max_points: int
) -> tuple[list[float], list[float]]:
    if len(x_values) <= max_points:
        return list(x_values), list(y_values)
    bucket_count = max(1, max_points // 2)
    bucket_size = (len(x_values) - 2) / bucket_count
    selected = {0, len(x_values) - 1}
    for bucket in range(bucket_count):
        start = 1 + int(bucket * bucket_size)
        end = 1 + int((bucket + 1) * bucket_size)
        if start >= end:
            continue
        y_slice = y_values[start:end]
        selected.add(start + min(range(len(y_slice)), key=y_slice.__getitem__))
        selected.add(start + max(range(len(y_slice)), key=y_slice.__getitem__))
    indices = sorted(selected)
    return [x_values[index] for index in indices], [y_values[index] for index in indices]


REFERENCE_COLORS = ["#C84B31", "#2F7D6D", "#7161A8", "#A76A24", "#3E6D9C"]
TRACE_COLORS = ["#1F4E79", "#C44E52", "#2A9D8F", "#7A5195", "#D17A22", "#4C72B0"]


def load_reference_peaks(path: Path | None) -> list[dict]:
    if path is None:
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("reference CSV has no header row")
        normalized = {
            field.strip().casefold().replace(" ", "_"): field for field in reader.fieldnames
        }
        position_key = next(
            (
                normalized[name]
                for name in ("position", "two_theta", "2theta", "two_theta_deg")
                if name in normalized
            ),
            None,
        )
        if position_key is None:
            raise ValueError(
                "reference CSV needs a position column: position, two_theta, or 2theta"
            )
        phase_key = next(
            (
                normalized[name]
                for name in ("label", "phase", "name")
                if name in normalized
            ),
            None,
        )
        intensity_key = next(
            (
                normalized[name]
                for name in ("intensity", "relative_intensity", "i")
                if name in normalized
            ),
            None,
        )
        references: list[dict] = []
        for row in reader:
            raw_position = (row.get(position_key) or "").strip()
            if not raw_position:
                continue
            intensity_text = (row.get(intensity_key) or "").strip() if intensity_key else ""
            references.append(
                {
                    "position": parse_float(raw_position),
                    "phase": (row.get(phase_key) or "Reference").strip()
                    if phase_key
                    else "Reference",
                    "intensity": parse_float(intensity_text) if intensity_text else 100.0,
                }
            )
    return references


def render_svg(
    patterns: Sequence[Pattern],
    references: Sequence[dict],
    args: argparse.Namespace,
    output_path: Path,
) -> None:
    width_px = args.width_px
    height_px = args.height_px
    left = 110.0
    right = 45.0
    top = 70.0
    bottom = 95.0 + (70.0 if references else 0.0)
    plot_width = width_px - left - right
    plot_height = height_px - top - bottom

    x_min = min(pattern.x[0] for pattern in patterns)
    x_max = max(pattern.x[-1] for pattern in patterns)
    displayed_values: list[float] = []
    for pattern in patterns:
        displayed_values.extend(
            pattern.plot_min * pattern.scale + pattern.offset
            for _ in [0]
        )
        displayed_values.extend(
            value * pattern.scale + pattern.offset for value in pattern.corrected
        )
        if args.show_baseline:
            displayed_values.extend(
                value * pattern.scale + pattern.offset for value in pattern.baseline
            )
        if args.show_raw:
            displayed_values.extend(
                value * pattern.scale + pattern.offset for value in pattern.raw
            )
    y_min = min(displayed_values)
    y_max = max(displayed_values)
    padding = 0.06 * (y_max - y_min or 1.0)
    y_min -= padding
    y_max += padding

    x_span = x_max - x_min or 1.0
    y_span = y_max - y_min or 1.0
    x_ticks = nice_ticks(x_min, x_max, 8)
    y_ticks = nice_ticks(y_min, y_max, 6)
    title = args.title or "XRD patterns"
    y_label = (
        "Normalized intensity (a.u.)"
        if args.normalize != "none"
        else "Intensity (a.u.)"
    )

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" '
            f'height="{height_px}" viewBox="0 0 {width_px} {height_px}">'
        ),
        "<defs>",
        (
            '<style>text{font-family:"Arial","Noto Sans CJK SC",'
            '"Microsoft YaHei",sans-serif;fill:#17212b}'
            ".axis{stroke:#17212b;stroke-width:1.4}"
            ".grid{stroke:#d8dee5;stroke-width:0.8}"
            ".tick{stroke:#17212b;stroke-width:1.0}</style>"
        ),
        (
            f'<clipPath id="plot-clip"><rect x="{left}" y="{top}" '
            f'width="{plot_width}" height="{plot_height}"/></clipPath>'
        ),
        "</defs>",
        f'<rect width="{width_px}" height="{height_px}" fill="#ffffff"/>',
    ]

    for tick in x_ticks:
        x = left + (tick - x_min) / x_span * plot_width
        parts.append(
            f'<line class="grid" x1="{x:.2f}" y1="{top}" '
            f'x2="{x:.2f}" y2="{top + plot_height}"/>'
        )
        parts.append(
            f'<line class="tick" x1="{x:.2f}" y1="{top + plot_height}" '
            f'x2="{x:.2f}" y2="{top + plot_height + 7}"/>'
        )
        parts.append(
            f'<text x="{x:.2f}" y="{top + plot_height + 27}" '
            f'text-anchor="middle" font-size="15">{format_number(tick)}</text>'
        )
    for tick in y_ticks:
        y = top + plot_height - (tick - y_min) / y_span * plot_height
        parts.append(
            f'<line class="grid" x1="{left}" y1="{y:.2f}" '
            f'x2="{left + plot_width}" y2="{y:.2f}"/>'
        )
        parts.append(
            f'<line class="tick" x1="{left - 7}" y1="{y:.2f}" '
            f'x2="{left}" y2="{y:.2f}"/>'
        )
        parts.append(
            f'<text x="{left - 13}" y="{y + 5:.2f}" text-anchor="end" '
            f'font-size="14">{format_number(tick)}</text>'
        )

    parts.append(
        f'<line class="axis" x1="{left}" y1="{top + plot_height}" '
        f'x2="{left + plot_width}" y2="{top + plot_height}"/>'
    )
    parts.append(
        f'<line class="axis" x1="{left}" y1="{top}" '
        f'x2="{left}" y2="{top + plot_height}"/>'
    )
    parts.append(
        f'<text x="{left + plot_width / 2:.2f}" y="{height_px - 25}" '
        f'text-anchor="middle" font-size="18">{html.escape(args.xlabel)}</text>'
    )
    parts.append(
        f'<text x="28" y="{top + plot_height / 2:.2f}" text-anchor="middle" '
        f'font-size="18" transform="rotate(-90 28 {top + plot_height / 2:.2f})">'
        f"{html.escape(y_label)}</text>"
    )
    parts.append(
        f'<text x="{left}" y="38" font-size="23" font-weight="600">'
        f"{html.escape(title)}</text>"
    )

    reference_sticks: list[str] = []
    if references:
        phase_names: list[str] = []
        for reference in references:
            if reference["phase"] not in phase_names:
                phase_names.append(reference["phase"])
        phase_colors = {
            phase: REFERENCE_COLORS[index % len(REFERENCE_COLORS)]
            for index, phase in enumerate(phase_names)
        }
        intensity_max = max(reference["intensity"] for reference in references)
        stick_base = top + plot_height + 40
        stick_height = 30.0
        for reference in references:
            x = left + (reference["position"] - x_min) / x_span * plot_width
            if x < left or x > left + plot_width:
                continue
            relative = reference["intensity"] / intensity_max if intensity_max else 1.0
            stick_top = stick_base + stick_height * max(0.12, relative)
            color = phase_colors[reference["phase"]]
            reference_sticks.append(
                f'<line x1="{x:.2f}" y1="{stick_base:.2f}" '
                f'x2="{x:.2f}" y2="{stick_top:.2f}" '
                f'stroke="{color}" stroke-width="2.2"/>'
            )
        for index, phase in enumerate(phase_names):
            legend_x = left + 8 + index * 155
            legend_y = stick_base + stick_height + 24
            parts.append(
                f'<line x1="{legend_x}" y1="{legend_y - 4}" '
                f'x2="{legend_x + 18}" y2="{legend_y - 4}" '
                f'stroke="{phase_colors[phase]}" stroke-width="3"/>'
            )
            parts.append(
                f'<text x="{legend_x + 24}" y="{legend_y}" '
                f'font-size="12" fill="{phase_colors[phase]}">'
                f"Ref. {html.escape(phase)}</text>"
            )

    for pattern_index, pattern in enumerate(patterns):
        color = TRACE_COLORS[pattern_index % len(TRACE_COLORS)]
        display_y = [
            value * pattern.scale + pattern.offset for value in pattern.corrected
        ]
        display_x, display_curve = downsample_curve(
            pattern.x, display_y, args.max_plot_points
        )
        if args.show_raw:
            raw_y = [value * pattern.scale + pattern.offset for value in pattern.raw]
            raw_x, raw_curve = downsample_curve(
                pattern.x, raw_y, args.max_plot_points
            )
            points = svg_points(
                raw_x,
                raw_curve,
                x_min,
                x_max,
                y_min,
                y_max,
                left,
                top,
                plot_width,
                plot_height,
            )
            parts.append(
                f'<polyline points="{points}" fill="none" stroke="{color}" '
                'stroke-width="1.0" opacity="0.30" clip-path="url(#plot-clip)"/>'
            )
        if args.show_baseline:
            baseline_y = [
                value * pattern.scale + pattern.offset for value in pattern.baseline
            ]
            baseline_x, baseline_curve = downsample_curve(
                pattern.x, baseline_y, args.max_plot_points
            )
            points = svg_points(
                baseline_x,
                baseline_curve,
                x_min,
                x_max,
                y_min,
                y_max,
                left,
                top,
                plot_width,
                plot_height,
            )
            parts.append(
                f'<polyline points="{points}" fill="none" stroke="{color}" '
                'stroke-width="1.1" stroke-dasharray="6 5" opacity="0.65" '
                'clip-path="url(#plot-clip)"/>'
            )
        points = svg_points(
            display_x,
            display_curve,
            x_min,
            x_max,
            y_min,
            y_max,
            left,
            top,
            plot_width,
            plot_height,
        )
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" '
            'stroke-width="2.2" stroke-linejoin="round" '
            'clip-path="url(#plot-clip)"/>'
        )

        for peak in pattern.peaks:
            x = left + (peak["x"] - x_min) / x_span * plot_width
            displayed_peak = peak["height"] * pattern.scale + pattern.offset
            y = top + plot_height - (displayed_peak - y_min) / y_span * plot_height
            parts.append(
                f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.8" '
                f'fill="#ffffff" stroke="{color}" stroke-width="2"/>'
            )
            if args.annotate_peaks:
                parts.append(
                    f'<text x="{x:.2f}" y="{y - 9:.2f}" text-anchor="middle" '
                    f'font-size="11" fill="{color}">{peak["x"]:.2f}</text>'
                )

        legend_x = left + plot_width - 8
        legend_y = top + 22 + pattern_index * 23
        parts.append(
            f'<line x1="{legend_x - 150}" y1="{legend_y - 5}" '
            f'x2="{legend_x - 125}" y2="{legend_y - 5}" '
            f'stroke="{color}" stroke-width="3"/>'
        )
        parts.append(
            f'<text x="{legend_x - 116}" y="{legend_y}" font-size="13">'
            f"{html.escape(pattern.name)}</text>"
        )

    parts.extend(reference_sticks)
    parts.append("</svg>")
    output_path.write_text("\n".join(parts), encoding="utf-8")


def write_processed_csv(patterns: Sequence[Pattern], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["pattern", "two_theta", "raw_intensity", "smoothed", "baseline", "corrected"]
        )
        for pattern in patterns:
            for index in range(len(pattern.x)):
                writer.writerow(
                    [
                        pattern.name,
                        pattern.x[index],
                        pattern.raw[index],
                        pattern.smooth[index],
                        pattern.baseline[index],
                        pattern.corrected[index],
                    ]
                )


def write_peak_table(patterns: Sequence[Pattern], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "pattern",
                "peak_number",
                "two_theta_deg",
                "peak_intensity",
                "relative_intensity_percent",
                "prominence",
                "fwhm_deg",
                "d_spacing_angstrom",
                "apparent_crystallite_size_nm",
            ]
        )
        for pattern in patterns:
            for peak in pattern.peaks:
                writer.writerow(
                    [
                        pattern.name,
                        peak["peak_number"],
                        peak["x"],
                        peak["height"],
                        peak["relative_intensity"],
                        peak["prominence"],
                        peak["fwhm_deg"],
                        peak["d_spacing_angstrom"],
                        peak["apparent_crystallite_size_nm"],
                    ]
                )


def maybe_float(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return value


def write_summary(
    patterns: Sequence[Pattern],
    args: argparse.Namespace,
    outputs: dict[str, Path],
    path: Path,
) -> None:
    summary = {
        "x_axis": args.xlabel,
        "wavelength_angstrom": args.wavelength,
        "sherrer_k": args.scherrer_k,
        "preprocessing": {
            "savgol_window": args.smooth_window,
            "savgol_order": args.smooth_order,
            "baseline": args.baseline,
            "snip_iterations": args.snip_iterations if args.baseline == "snip" else None,
            "normalization": args.normalize,
        },
        "peak_detection": {
            "prominence_fraction_of_trace_maximum": args.peak_prominence,
            "minimum_height_fraction_of_trace_maximum": args.min_peak_height,
            "minimum_distance_deg": args.min_peak_distance,
        },
        "patterns": [
            {
                "name": pattern.name,
                "source": str(pattern.source),
                "points": len(pattern.x),
                "two_theta_min": pattern.x[0],
                "two_theta_max": pattern.x[-1],
                "offset_for_plot": pattern.offset,
                "peaks": [
                    {
                        "peak_number": peak["peak_number"],
                        "two_theta_deg": peak["x"],
                        "peak_intensity": peak["height"],
                        "relative_intensity_percent": peak["relative_intensity"],
                        "prominence": peak["prominence"],
                        "fwhm_deg": maybe_float(peak["fwhm_deg"]),
                        "d_spacing_angstrom": maybe_float(peak["d_spacing_angstrom"]),
                        "apparent_crystallite_size_nm": maybe_float(
                            peak["apparent_crystallite_size_nm"]
                        ),
                    }
                    for peak in pattern.peaks
                ],
            }
            for pattern in patterns
        ],
        "outputs": {key: str(value) for key, value in outputs.items()},
        "notes": [
            "Peak positions are maxima of the smoothed, baseline-corrected trace.",
            "FWHM is approximated from half-height crossings and may be unreliable for overlapping peaks.",
            "Scherrer sizes are apparent values; instrument broadening, strain, and shape factors are not corrected.",
            "Phase identification requires a reference database or supplied reference peaks.",
        ],
    }
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def expand_inputs(patterns: Sequence[str]) -> list[Path]:
    files: list[Path] = []
    seen: set[Path] = set()
    for value in patterns:
        matches = [Path(item) for item in glob.glob(value)]
        if not matches and Path(value).exists():
            matches = [Path(value)]
        for path in matches:
            resolved = path.resolve()
            if resolved not in seen:
                files.append(path)
                seen.add(resolved)
    return files


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Analyze common powder-XRD traces and create a publication-ready SVG plot. "
            "Supports CSV/TXT/XY/DAT and XRDML."
        )
    )
    parser.add_argument("inputs", nargs="+", help="input files or quoted glob patterns")
    parser.add_argument(
        "--out-dir", default="xrd_results", help="output directory (default: xrd_results)"
    )
    parser.add_argument(
        "--prefix", default="xrd", help="output filename prefix (default: xrd)"
    )
    parser.add_argument(
        "--labels",
        nargs="+",
        help="display label for each input, in the same order as the resolved files",
    )
    parser.add_argument("--x-column", help="zero-based x column index or header name")
    parser.add_argument("--y-column", help="zero-based y column index or header name")
    parser.add_argument("--title", default="XRD patterns")
    parser.add_argument("--xlabel", default="2θ (degree)")
    parser.add_argument(
        "--wavelength",
        type=float,
        default=1.5406,
        help="X-ray wavelength in angstrom (default: Cu K-alpha 1.5406)",
    )
    parser.add_argument(
        "--normalize",
        choices=("max", "minmax", "none"),
        default="max",
        help="trace normalization for plotting (default: max)",
    )
    parser.add_argument(
        "--offset",
        type=float,
        help="vertical offset per trace; omit for automatic spacing",
    )
    parser.add_argument(
        "--smooth-window",
        type=int,
        default=5,
        help="Savitzky-Golay window in points; 1 disables smoothing (default: 5)",
    )
    parser.add_argument(
        "--smooth-order",
        type=int,
        default=3,
        help="Savitzky-Golay polynomial order (default: 3)",
    )
    parser.add_argument(
        "--baseline",
        choices=("snip", "linear", "none"),
        default="snip",
        help="baseline method (default: snip)",
    )
    parser.add_argument(
        "--snip-iterations",
        type=int,
        default=25,
        help="SNIP baseline clipping width (default: 25)",
    )
    parser.add_argument(
        "--peak-prominence",
        type=float,
        default=0.08,
        help="minimum peak prominence as a fraction of trace maximum (default: 0.08)",
    )
    parser.add_argument(
        "--min-peak-height",
        type=float,
        default=0.02,
        help="minimum peak height as a fraction of trace maximum (default: 0.02)",
    )
    parser.add_argument(
        "--min-peak-distance",
        type=float,
        default=0.15,
        help="minimum peak separation in x-axis units (default: 0.15)",
    )
    parser.add_argument(
        "--max-peaks",
        type=int,
        default=30,
        help="maximum number of peaks retained per trace (default: 30)",
    )
    parser.add_argument(
        "--scherrer-k",
        type=float,
        default=0.9,
        help="Scherrer shape factor K (default: 0.9)",
    )
    parser.add_argument(
        "--reference-csv",
        help="CSV with position[,label][,intensity] reference peaks",
    )
    parser.add_argument(
        "--show-raw",
        action="store_true",
        help="draw the raw trace faintly behind the processed trace",
    )
    parser.add_argument(
        "--show-baseline",
        action="store_true",
        help="draw the estimated baseline as a dashed line",
    )
    parser.add_argument(
        "--annotate-peaks",
        action="store_true",
        help="label detected peaks with their two-theta positions",
    )
    parser.add_argument(
        "--keep-negative",
        action="store_true",
        help="retain negative corrected intensities after baseline subtraction",
    )
    parser.add_argument("--width-px", type=int, default=1600, help="SVG width")
    parser.add_argument("--height-px", type=int, default=1000, help="SVG height")
    parser.add_argument(
        "--max-plot-points",
        type=int,
        default=6000,
        help="maximum plotted points per trace while retaining local extrema",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    if args.smooth_window < 1:
        parser.error("--smooth-window must be at least 1")
    if args.smooth_order < 0:
        parser.error("--smooth-order must be non-negative")
    if not (0 <= args.peak_prominence <= 1):
        parser.error("--peak-prominence must be between 0 and 1")
    if not (0 <= args.min_peak_height <= 1):
        parser.error("--min-peak-height must be between 0 and 1")
    if args.min_peak_distance <= 0:
        parser.error("--min-peak-distance must be positive")
    if args.max_peaks < 1:
        parser.error("--max-peaks must be positive")
    if args.wavelength <= 0:
        parser.error("--wavelength must be positive")
    if args.scherrer_k <= 0:
        parser.error("--scherrer-k must be positive")
    if args.width_px < 600 or args.height_px < 450:
        parser.error("figure dimensions must be at least 600 x 450 pixels")
    if args.max_plot_points < 100:
        parser.error("--max-plot-points must be at least 100")

    inputs = expand_inputs(args.inputs)
    if not inputs:
        parser.error("no input files matched")
    if args.labels and len(args.labels) != len(inputs):
        parser.error(
            f"received {len(args.labels)} labels for {len(inputs)} resolved input files"
        )
    labels = args.labels or [path.stem for path in inputs]

    x_column = args.x_column
    y_column = args.y_column

    patterns: list[Pattern] = []
    for path, label in zip(inputs, labels):
        try:
            x_values, y_values = read_spectrum(path, x_column, y_column)
            clean_x, clean_y = clean_series(x_values, y_values)
            pattern = Pattern(name=label, source=path.resolve(), x=clean_x, raw=clean_y)
            preprocess_pattern(pattern, args)
            patterns.append(pattern)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"error: {path}: {exc}") from exc

    if args.offset is None:
        spacing = 1.08 if len(patterns) > 1 else 0.0
    else:
        spacing = args.offset
    for index, pattern in enumerate(patterns):
        pattern.offset = index * spacing

    output_dir = Path(args.out_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    svg_path = output_dir / f"{args.prefix}.svg"
    processed_path = output_dir / f"{args.prefix}_processed.csv"
    peaks_path = output_dir / f"{args.prefix}_peaks.csv"
    summary_path = output_dir / f"{args.prefix}_summary.json"
    outputs = {
        "svg": svg_path,
        "processed_csv": processed_path,
        "peaks_csv": peaks_path,
        "summary_json": summary_path,
    }

    references = load_reference_peaks(
        Path(args.reference_csv).resolve() if args.reference_csv else None
    )
    render_svg(patterns, references, args, svg_path)
    write_processed_csv(patterns, processed_path)
    write_peak_table(patterns, peaks_path)
    write_summary(patterns, args, outputs, summary_path)

    print(f"plot: {svg_path}")
    print(f"processed data: {processed_path}")
    print(f"peaks: {peaks_path}")
    print(f"summary: {summary_path}")
    for pattern in patterns:
        print(f"{pattern.name}: {len(pattern.x)} points, {len(pattern.peaks)} peaks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

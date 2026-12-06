"""Frames of a dot swarm that spells "syntropy", scatters and is pulled back into place."""

import math
import random

LAST_FRAME = 60
WORD = "syntropy"

# Each letter is 3 columns wide and 5 rows tall.
FONT = {
    "s": ["###", "#..", "###", "..#", "###"],
    "y": ["#.#", "#.#", "###", ".#.", ".#."],
    "n": ["##.", "#.#", "#.#", "#.#", "#.#"],
    "t": ["###", ".#.", ".#.", ".#.", ".#."],
    "r": ["##.", "#.#", "##.", "#.#", "#.#"],
    "o": ["###", "#.#", "#.#", "#.#", "###"],
    "p": ["###", "#.#", "###", "#..", "#.."],
}
LETTER_HEIGHT = 5


def target_points(width, height):
    """The (x, y) cells of the word, centred in a grid of this size."""
    rows = [" ".join(FONT[letter][row] for letter in WORD) for row in range(LETTER_HEIGHT)]
    left = (width - len(rows[0])) // 2
    top = (height - LETTER_HEIGHT) // 2
    return [
        (left + x, top + y)
        for y, row in enumerate(rows)
        for x, cell in enumerate(row)
        if cell == "#"
    ]


def dot_positions(width, height, number, seed):
    """Where each dot is in this frame, in the same order as target_points.

    Each dot has its own fixed random direction. The spread grows to a peak at the middle
    frame and shrinks back to zero at the last frame.
    """
    random_directions = random.Random(seed)
    spread = math.sin(math.pi * number / LAST_FRAME)
    positions = []
    for x, y in target_points(width, height):
        direction_x = random_directions.uniform(-1, 1)
        direction_y = random_directions.uniform(-1, 1)
        moved_x = x + round(direction_x * spread * width / 2)
        moved_y = y + round(direction_y * spread * height / 2)
        positions.append((min(max(moved_x, 0), width - 1), min(max(moved_y, 0), height - 1)))
    return positions


def frame(width, height, number, seed=0):
    """The grid for one frame: a list of `height` strings, each `width` characters long."""
    grid = [[" "] * width for _ in range(height)]
    for x, y in dot_positions(width, height, number, seed):
        grid[y][x] = "·"
    return ["".join(row) for row in grid]

import pytest

from syntropy.swarm import LAST_FRAME, dot_positions, frame, target_points

SIZES = [(80, 24), (40, 10)]


def mean_distance(width, height, number):
    dots = dot_positions(width, height, number, seed=7)
    pairs = zip(dots, target_points(width, height), strict=True)
    distances = [((x - tx) ** 2 + (y - ty) ** 2) ** 0.5 for (x, y), (tx, ty) in pairs]
    return sum(distances) / len(distances)


def dots_in(grid):
    return {(x, y) for y, row in enumerate(grid) for x, char in enumerate(row) if char != " "}


def test_same_inputs_give_identical_frames():
    assert frame(80, 24, 10, seed=3) == frame(80, 24, 10, seed=3)


@pytest.mark.parametrize("width, height", SIZES)
def test_first_and_last_frame_spell_the_word_on_the_target_points(width, height):
    targets = set(target_points(width, height))
    assert dots_in(frame(width, height, 0, seed=7)) == targets
    assert dots_in(frame(width, height, LAST_FRAME, seed=7)) == targets


@pytest.mark.parametrize("width, height", SIZES)
def test_dots_are_farther_from_their_targets_in_the_middle(width, height):
    middle = mean_distance(width, height, LAST_FRAME // 2)
    assert middle > mean_distance(width, height, 0)
    assert middle > mean_distance(width, height, LAST_FRAME)


@pytest.mark.parametrize("width, height", SIZES)
def test_every_frame_fits_the_given_size(width, height):
    for number in range(LAST_FRAME + 1):
        grid = frame(width, height, number, seed=7)
        assert len(grid) == height
        assert all(len(row) == width for row in grid)

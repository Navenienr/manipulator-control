from robot_pc.program.motion import blend, blend_acceleration, blend_velocity, joints_duration, joints_sample


def test_blend_rests_at_the_ends():
    assert blend(0) == 0
    assert blend(1) == 1
    assert blend_velocity(0) == 0
    assert blend_velocity(1) == 0
    assert blend_acceleration(0) == 0
    assert blend_acceleration(1) == 0


def test_angle_in_the_middle_stays_between_the_ends():
    start = [0, -10, 20, 5, -8, 4]
    end = [12, -10, -4, 5, 6, -6]
    sample = joints_sample(start, end, 0.3)
    for left, right, value in zip(start, end, sample):
        low, high = min(left, right), max(left, right)
        assert low - 1e-9 <= value <= high + 1e-9
    assert start[0] < sample[0] < end[0]


def test_empty_segment_has_zero_duration():
    angles = [1, 2, 3, 4, 5, 6]
    assert joints_duration(angles, angles, 30) == 0
    assert joints_duration([0, 0, 0, 0, 0, 0], [0, 0, 30, 0, 0, 0], 10) == 3

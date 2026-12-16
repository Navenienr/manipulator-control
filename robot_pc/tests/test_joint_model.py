from robot_pc.link.joint_model import JointModel, Piece, Retreat
from robot_pc.link.polynomial import rest_coefficients


def _retreat(t_h: int = 200_000) -> Retreat:
    return Retreat(1, t_h, t_h + 500_000, rest_coefficients(0, 10, 500_000))


def test_late_horizon_does_not_replace_the_slot():
    joint = JointModel(0)
    assert joint.arm_retreat(_retreat(50_000), now_us=40_000) is False
    assert joint.retreat is None
    assert joint.state == "Idle"


def test_ninth_piece_is_rejected_and_a_repeat_is_ignored():
    joint = JointModel(0)
    assert joint.arm_retreat(_retreat(), now_us=0)
    first = None
    for seq in range(8):
        piece = Piece(seq, seq * 1000, (seq + 1) * 1000, rest_coefficients(0, 1, 1000))
        assert joint.push_piece(piece) is True
        if seq == 0:
            first = piece
    assert joint.push_piece(Piece(8, 8000, 9000, rest_coefficients(0, 1, 1000))) is False
    assert len(joint.ring) == 8
    assert joint.push_piece(first) is True
    assert len(joint.ring) == 8


def test_watchdog_without_retreat_holds_the_angle():
    joint = JointModel(3)
    joint.heartbeat(0)
    joint.tick(200_000)
    assert joint.state == "Holding"
    assert joint.angle == 3
    joint.tick(400_000)
    assert joint.angle == 3


def test_estop_clears_the_retreat_and_holds():
    joint = JointModel(0)
    assert joint.arm_retreat(_retreat(), now_us=0)
    joint.heartbeat(0)
    joint.push_piece(Piece(1, 0, 200_000, rest_coefficients(0, 20, 200_000)))
    joint.tick(50_000)
    moved = joint.angle
    joint.estop(50_000)
    assert joint.retreat is None
    assert joint.ring == []
    assert joint.state == "Fault"
    joint.tick(900_000)
    assert joint.angle == moved
    assert joint.state == "Fault"

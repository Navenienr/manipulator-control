import pytest

from robot_pc.link.supervisor import Supervisor


def _arm() -> Supervisor:
    return Supervisor([0, 0, 0], [12, -8, 5], max_deg_s=120, max_deg_s2=800)


def test_break_of_one_joint_brings_the_arm_to_one_pose():
    arm = _arm()
    arm.service(0, [40, -30, 25])
    for now in range(0, 250_000, 50_000):
        arm.service(now)
    arm.drop(1)
    for now in range(250_000, 1_200_000, 50_000):
        arm.service(now)
    assert all(joint.retreat is not None for joint in arm.joints)
    finished = max(joint.retreat.t_end_us for joint in arm.joints)
    arm.service(finished)
    assert [joint.angle for joint in arm.joints] == pytest.approx([12, -8, 5], abs=0.05)
    assert {joint.state for joint in arm.joints} == {"HoldingSafe"}


def test_estop_cancels_the_retreat_and_stays_put():
    arm = _arm()
    arm.service(0, [40, -30, 25])
    arm.service(100_000)
    arm.estop(100_000)
    held = [joint.angle for joint in arm.joints]
    assert held != pytest.approx([12, -8, 5], abs=0.5)
    assert all(joint.retreat is None for joint in arm.joints)
    assert {joint.state for joint in arm.joints} == {"Fault"}
    arm.service(2_000_000)
    assert [joint.angle for joint in arm.joints] == pytest.approx(held)
    assert {joint.state for joint in arm.joints} == {"Fault"}


def test_jog_silence_holds_without_retreat():
    arm = _arm()
    arm.jog(0, [4, 0, 0])
    arm.service(100_000)
    assert arm.joints[0].state == "Executing"
    arm.service(400_000)
    assert {joint.state for joint in arm.joints} == {"Holding"}
    held = [joint.angle for joint in arm.joints]
    arm.service(700_000)
    assert [joint.angle for joint in arm.joints] == pytest.approx(held)
    assert {joint.state for joint in arm.joints} == {"Holding"}

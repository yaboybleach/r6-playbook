import numpy as np

from r6playbook.motion import fit_rotation, rays


def test_rotation_fit_recovers_a_pure_turn():
    rng = np.random.default_rng(0)
    p0 = rng.uniform([20, 20], [300, 160], size=(60, 2))
    focal, shape, stretch = 90.0, (180, 320), 1.0
    u0 = rays(p0, shape, focal, stretch)
    a = np.radians(3)                     # 3 degree yaw
    R = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    R_fit, err = fit_rotation(u0, u0 @ R.T)
    assert np.allclose(R_fit, R, atol=1e-6) and err.max() < 1e-6

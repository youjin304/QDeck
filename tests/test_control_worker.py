import unittest
from unittest.mock import Mock, patch

from qdeck_ec import ControlWorker


class ControlWorkerTests(unittest.TestCase):
    def test_sensor_initialization_failure_stops_monitoring(self):
        controller = Mock()
        worker = ControlWorker(Mock(), controller, Mock(), use_sim=True)
        with (patch("qdeck_ec.build_sensors", side_effect=RuntimeError("sensor startup failed")),
              patch("qdeck_ec.Log.exception") as log):
            worker.start()
            worker.thread.join(timeout=2)
        self.assertFalse(worker.thread.is_alive())
        self.assertFalse(worker.running)
        controller.firmware_sample_failed.assert_called_once_with()
        log.assert_called_once()

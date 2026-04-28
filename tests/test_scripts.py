import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "check_realtime_runtime.ps1"
PACKAGE_SCRIPT_PATH = PROJECT_ROOT / "scripts" / "package_realtime_bundle.ps1"
SMOKE_SCRIPT_PATH = PROJECT_ROOT / "scripts" / "run_realtime_demo_smoke.py"


class ScriptTests(unittest.TestCase):
    def test_check_script_preserves_existing_cloud_urls(self):
        env = os.environ.copy()
        env["CLOUD_ASR_URL"] = "https://example.com/asr"
        env["CLOUD_TTS_URL"] = "https://example.com/tts"

        command = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            f"$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; & '{SCRIPT_PATH}'",
        ]
        result = subprocess.run(
            command,
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        json_start = result.stdout.find("{")
        self.assertNotEqual(json_start, -1, msg=result.stdout)
        payload = json.loads(result.stdout[json_start:])
        self.assertTrue(payload["cloud_asr_configured"])
        self.assertTrue(payload["cloud_tts_configured"])

    def test_check_script_loads_env_file_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / "trial.env"
            env_file.write_text(
                "\n".join(
                    [
                        "DEMO_LLM_MODE=mock",
                        "ASR_BACKEND=disabled",
                        "TTS_BACKEND=disabled",
                        "MODELS_ROOT=./models",
                        "DB_PATH=./trial.sqlite3",
                        "RUNTIME_LOG_DIR=./runtime_logs",
                    ]
                ),
                encoding="utf-8",
            )

            command = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                f"$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; & '{SCRIPT_PATH}' -EnvFile '{env_file}'",
            ]
            result = subprocess.run(
                command,
                cwd=str(PROJECT_ROOT),
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )

            self.assertEqual(result.returncode, 0, msg=result.stderr)
            json_start = result.stdout.find("{")
            self.assertNotEqual(json_start, -1, msg=result.stdout)
            payload = json.loads(result.stdout[json_start:])
            self.assertEqual(payload["llm_mode"], "mock")
            self.assertTrue(payload["db_path"].endswith("trial.sqlite3"))

    def test_package_script_creates_bundle_with_docs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            command = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                (
                    "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                    f"& '{PACKAGE_SCRIPT_PATH}' -DestinationRoot '{temp_dir}' -BundleName 'trial_bundle' -SkipArchive"
                ),
            ]
            result = subprocess.run(
                command,
                cwd=str(PROJECT_ROOT),
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )

            self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
            bundle_root = Path(temp_dir) / "trial_bundle"
            self.assertTrue(bundle_root.exists(), msg=result.stdout)
            self.assertTrue((bundle_root / "docs" / "realtime_trial_install.md").exists())
            self.assertTrue((bundle_root / "scripts" / "check_realtime_runtime.ps1").exists())

    def test_realtime_smoke_script_passes(self):
        result = subprocess.run(
            ["python", str(SMOKE_SCRIPT_PATH)],
            cwd=str(PROJECT_ROOT),
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
        self.assertIn("[smoke] PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()

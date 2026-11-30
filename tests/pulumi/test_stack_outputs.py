# Copyright 2025 DataRobot, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
from pathlib import Path
from typing import Any

import pulumi
import pytest

from datarobot_pulumi_utils.pulumi import stack_outputs as so

MANIFEST = """\
name: my-agent
artifact:
  spec:
    containerGroups:
      - containers:
          - name: main
            environmentVars:
              - source: api-key
              - source: string
                name: LLM_MODEL
                value: some-model
              # >>> infra outputs: written by `pulumi up`. Don't edit by hand.
              # <<< infra outputs
            port: 8080
"""

# One run of the stack: what goes in, and the files it writes.
OUTPUTS = {
    "DATAROBOT_USE_CASE_ID": "uc1",
    "MEMORY_SPACE_ID": "ms1",
    "MEM0_ENABLED": True,
    "PORT_N": 3,
    "API_TOKEN": "s3cret",
}

DOTENV = """\
DATAROBOT_ENDPOINT=https://app.datarobot.com/api/v2
export MEMORY_SPACE_ID=old
"""

DOTENV_WRITTEN = """\
DATAROBOT_ENDPOINT=https://app.datarobot.com/api/v2
export MEMORY_SPACE_ID=ms1
DATAROBOT_USE_CASE_ID=uc1
MEM0_ENABLED=true
PORT_N=3
"""

MANIFEST_WRITTEN = """\
name: my-agent
useCaseId: uc1
artifact:
  spec:
    containerGroups:
      - containers:
          - name: main
            environmentVars:
              - source: api-key
              - source: string
                name: LLM_MODEL
                value: some-model
              # >>> infra outputs: written by `pulumi up`. Don't edit by hand.
              - source: string
                name: MEM0_ENABLED
                value: "true"
              - source: string
                name: MEMORY_SPACE_ID
                value: "ms1"
              - source: string
                name: PORT_N
                value: "3"
              # <<< infra outputs
            port: 8080
"""


def stack_outputs() -> dict[str, Any]:
    """OUTPUTS with API_TOKEN as a secret, which neither file gets."""
    return {**OUTPUTS, "API_TOKEN": pulumi.Output.secret(OUTPUTS["API_TOKEN"])}


class _Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str, dict[str, Any]]:
        return f"{args.name}-id", args.inputs

    def call(self, args: pulumi.runtime.MockCallArgs) -> dict[str, Any]:
        return {}


@pytest.fixture(autouse=True)
def mocks() -> None:
    pulumi.runtime.set_mocks(_Mocks(), preview=False)


def run(write: Any, path: Path, outputs: dict[str, Any]) -> None:
    """Call ``write`` inside a Pulumi runtime and wait for it."""
    pulumi.runtime.test(lambda: write(path, outputs))()


def run_manifest(tmp_path: Path, manifest: str, outputs: dict[str, Any]) -> str:
    path = tmp_path / ".datarobot.yaml"
    if not path.exists():
        path.write_text(manifest)
    run(so.write_manifest, path, outputs)
    return path.read_text()


# dotenv


def test_appends_when_missing():
    assert so.set_dotenv("A=1", {"DATAROBOT_USE_CASE_ID": "uc1"}) == "A=1\nDATAROBOT_USE_CASE_ID=uc1\n"
    assert so.set_dotenv("", {"DATAROBOT_USE_CASE_ID": "uc1"}) == "DATAROBOT_USE_CASE_ID=uc1\n"


def test_replaces_in_place_and_drops_later_duplicates():
    text = "A=1\nexport DATAROBOT_USE_CASE_ID = old\nB=2\nDATAROBOT_USE_CASE_ID=older\n# DATAROBOT_USE_CASE_ID=x\n"
    assert so.set_dotenv(text, {"DATAROBOT_USE_CASE_ID": "uc1"}) == (
        "A=1\nexport DATAROBOT_USE_CASE_ID=uc1\nB=2\n# DATAROBOT_USE_CASE_ID=x\n"
    )


def test_leaves_similar_names_alone():
    text = "DATAROBOT_USE_CASE_ID_OLD=x\n"
    assert so.set_dotenv(text, {"DATAROBOT_USE_CASE_ID": "uc1"}) == text + "DATAROBOT_USE_CASE_ID=uc1\n"


def test_write_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(DOTENV)
    run(so.write_dotenv, dotenv, stack_outputs())
    assert dotenv.read_text() == DOTENV_WRITTEN


def test_write_dotenv_creates_the_file(tmp_path):
    dotenv = tmp_path / ".env"
    run(so.write_dotenv, dotenv, {"MEMORY_SPACE_ID": "space"})
    assert dotenv.read_text() == "MEMORY_SPACE_ID=space\n"


def test_preview_writes_nothing(tmp_path):
    pulumi.runtime.set_mocks(_Mocks(), preview=True)
    dotenv = tmp_path / ".env"
    run(so.write_dotenv, dotenv, {"MEMORY_SPACE_ID": "space"})
    assert not dotenv.exists()


def test_secrets_are_skipped(tmp_path):
    dotenv = tmp_path / ".env"
    run(so.write_dotenv, dotenv, {"API_TOKEN": pulumi.Output.secret("s3cret"), "CRED_ID": "c1"})
    assert dotenv.read_text() == "CRED_ID=c1\n"


def test_names_must_be_env_shaped(tmp_path):
    with pytest.raises(ValueError, match="memory_space_id"):
        so.write_dotenv(tmp_path / ".env", {"memory_space_id": "a"})
    with pytest.raises(ValueError):
        so.write_dotenv(tmp_path / ".env", {"MEMORY_SPACE_ID\n": "a"})


# manifest


def test_write_manifest(tmp_path):
    assert run_manifest(tmp_path, MANIFEST, stack_outputs()) == MANIFEST_WRITTEN


def test_change_and_remove(tmp_path):
    run_manifest(tmp_path, MANIFEST, {"MEMORY_SPACE_ID": "one", "OLD_ID": "x"})
    text = run_manifest(tmp_path, MANIFEST, {"MEMORY_SPACE_ID": "two"})
    assert '"two"' in text and "OLD_ID" not in text
    assert so.describe_changes({"MEMORY_SPACE_ID": "one", "OLD_ID": "x"}, {"MEMORY_SPACE_ID": "two"}) == [
        "  ~ MEMORY_SPACE_ID=two (was one)",
        "  - OLD_ID",
    ]


def test_removing_every_output_empties_the_block(tmp_path):
    run_manifest(tmp_path, MANIFEST, {"MEMORY_SPACE_ID": "one"})
    assert run_manifest(tmp_path, MANIFEST, {}) == MANIFEST


def test_idempotent(tmp_path):
    outputs = {"MEMORY_SPACE_ID": "abc", "MEM0_SPACE_ID": "def"}
    first = run_manifest(tmp_path, MANIFEST, outputs)
    assert run_manifest(tmp_path, MANIFEST, outputs) == first


def test_the_use_case_becomes_the_top_level_use_case_id(tmp_path):
    outputs = {"DATAROBOT_USE_CASE_ID": "uc1", "MEMORY_SPACE_ID": "abc"}
    text = run_manifest(tmp_path, MANIFEST, outputs)
    assert text.startswith("name: my-agent\nuseCaseId: uc1\nartifact:\n")
    assert "DATAROBOT_USE_CASE_ID" not in text and "name: MEMORY_SPACE_ID\n" in text
    changed = run_manifest(tmp_path, MANIFEST, {**outputs, "DATAROBOT_USE_CASE_ID": "uc2"})
    assert changed == text.replace("uc1", "uc2")


def test_entries_line_up_with_the_list_when_comments_were_reindented(tmp_path):
    shifted = MANIFEST.replace("              # >>>", "                # >>>").replace(
        "              # <<<", "                # <<<"
    )
    text = run_manifest(tmp_path, shifted, {"MEMORY_SPACE_ID": "abc"})
    assert "\n              - source: string\n                name: MEMORY_SPACE_ID\n" in text


def test_secret_and_non_scalar_outputs_skipped(tmp_path):
    outputs = {"API_TOKEN": pulumi.Output.secret("s3cret"), "NESTED": {"a": 1}, "NULLED": None, "CRED_ID": "c1"}
    text = run_manifest(tmp_path, MANIFEST, outputs)
    assert "s3cret" not in text and "NESTED" not in text and "NULLED" not in text
    assert "name: CRED_ID\n" in text


def test_values_needing_quotes_round_trip():
    value = 'a: b # "c"\\d'
    text, _ = so.update_manifest(MANIFEST, {"WEIRD": value})
    _, previous = so.update_manifest(text, {"WEIRD": value})
    assert previous == {"WEIRD": value}


def test_missing_markers_fails_and_leaves_file(tmp_path):
    manifest = MANIFEST.replace("              # <<< infra outputs\n", "")
    with pytest.raises(so.ManifestError):
        run_manifest(tmp_path, manifest, {"MEMORY_SPACE_ID": "abc"})
    assert (tmp_path / ".datarobot.yaml").read_text() == manifest


def test_name_clash_fails(tmp_path):
    with pytest.raises(so.ManifestError, match="LLM_MODEL declared both"):
        run_manifest(tmp_path, MANIFEST, {"LLM_MODEL": "other"})
    assert (tmp_path / ".datarobot.yaml").read_text() == MANIFEST


def test_name_with_trailing_comment_clashes():
    with pytest.raises(so.ManifestError, match="LLM_MODEL declared both"):
        so.update_manifest(MANIFEST.replace("name: LLM_MODEL", "name: LLM_MODEL  # set by hand"), {"LLM_MODEL": "x"})


def test_empty_environment_vars_lines_up_with_marker():
    manifest = "- name: main\n  environmentVars:\n    # >>> infra outputs\n    # <<< infra outputs\n"
    text, _ = so.update_manifest(manifest, {"A": "1"})
    assert text == (
        "- name: main\n"
        "  environmentVars:\n"
        "    # >>> infra outputs\n"
        "    - source: string\n"
        "      name: A\n"
        '      value: "1"\n'
        "    # <<< infra outputs\n"
    )


def test_commented_names_do_not_clash(tmp_path):
    manifest = MANIFEST.replace(
        "              # >>>",
        "              # - source: string\n              #   name: MEM0_SPACE_ID\n              # >>>",
    )
    assert "name: MEM0_SPACE_ID\n" in run_manifest(tmp_path, manifest, {"MEM0_SPACE_ID": "m"})


def test_empty_block_is_unchanged():
    assert so.update_manifest(MANIFEST, {}) == (MANIFEST, {})

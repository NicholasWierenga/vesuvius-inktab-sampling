# SPDX-License-Identifier: MIT
"""Bind a reviewed local-inspect-v1 job and its fresh plan to a sender.

Use the authenticated workflow/ and localstore/ modules on the import path.
The host supplies absolute Linux path strings and independent digests. It owns
physical registration, mesh and reader verification, build and source trust.
"""

from hashlib import sha256

import contract
import index_check
import prepare


def _version(path):
    # Match the full localstore version tuple and reject new symlink ancestors.
    contract.require(path.resolve(strict=True) == path)
    return prepare._stamp(path.lstat())


def admit_job(*, job, job_pin, request, request_pin, confirm=None, cancelled=None):
    """Return the pinned job document and keyword arguments for send_plan.

    The request pin must come from successful planning with this very job,
    mesh and reader. Matching a rectangle alone cannot establish ray identity.
    After closing the pipe call options["confirm"](final=True) for full readback.
    The controller still verifies the renderer, inputs, packet and closed product.
    """
    if any(f is not None and not callable(f) for f in (confirm, cancelled)):
        raise TypeError("expected callable confirmation and cancellation hooks")
    contract.require(contract.pin(job_pin) and contract.pin(request_pin))
    job_path, plan_path = map(contract.path, (job, request))
    job_stamp = contract.stamp(job_path)
    raw = contract.read(job_path, 65536)
    contract.require(sha256(raw).hexdigest() == job_pin)
    doc = contract.parse(raw)
    mesh, group = contract.registration(doc)
    contract.require(doc["mode"] in ("direct", "fast") and doc["step"] == 20
                     and not plan_path.is_relative_to(group)
                     and not plan_path.is_relative_to(mesh))

    original = prepare.request_bytes(plan_path)
    plan = prepare.parse(original[0], request_pin)
    parent = plan["parent"]
    contract.require(plan["coreSha256"] == contract.CORE
                     and plan["shape"] == doc["shape"] and plan["target"] == doc["target"]
                     and parent["step"] == doc["step"]
                     and 12 * parent["w"] * parent["h"] <= (96 << 20)
                     and len(plan["keys"]) <= prepare.MAX_KEYS)

    identity = doc["group"]
    pins = dict(name=identity["name"], shape=tuple(plan["shape"]),
                group_pin=identity["groupSha256"], array_pin=identity["arraySha256"])
    headers = prepare.snapshot(group, pins)
    level, layout, marks = headers
    contract.require(prepare.check_codecs(layout.codecs) == identity["codec"])
    paths = (group, level, group / "zarr.json", level / "zarr.json")
    # At most 64 selected paths, including shards with only indexed fill.
    # Empty requests select nothing. No index or body reads in this adapter.
    shards = tuple(index_check.locations(group, plan["keys"]))
    versions = index_check.snapshot(shards)

    def recheck(*, final=False):
        contract.require(type(final) is bool)
        if confirm is not None and confirm() is not None:
            raise ValueError("confirmation must succeed silently or raise")
        contract.require(contract.stamp(job_path) == job_stamp
                         and contract.read(job_path, 65536) == raw)
        if final:
            contract.require(prepare.request_bytes(plan_path) == original
                             and prepare.snapshot(group, pins) == headers)
        else:
            # The sender immediately follows each gate with its own full
            # bind or recheck. Preserve the earlier admission's path versions.
            contract.require(_version(plan_path) == original[1]
                             and tuple(map(_version, paths)) == marks)
        contract.require(index_check.snapshot(shards) == versions)

    options = dict(request=request, request_pin=request_pin, group=str(group),
                   name=pins["name"], group_pin=pins["group_pin"], array_pin=pins["array_pin"],
                   approved_packet=doc["packetSha256"], confirm=recheck, cancelled=cancelled)
    return doc, options


def from_job(*, job, job_pin, request, request_pin, confirm=None, cancelled=None):
    """Return only send_plan options. After close call options["confirm"](final=True)."""
    return admit_job(job=job, job_pin=job_pin, request=request, request_pin=request_pin,
                     confirm=confirm, cancelled=cancelled)[1]

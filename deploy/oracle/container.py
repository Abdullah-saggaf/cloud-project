#!/usr/bin/env python3
"""Runs a one-time command with the app's image, or adds a second copy of the app.

Oracle's Container Instances have no "open a terminal" button. So a command such as
init-db runs in a short-lived container, which gets the same image, settings and
network as the running app. Run this in Cloud Shell, where `oci` is already signed in:

    python3 deploy/oracle/container.py run  INSTANCE_OCID init-db
    python3 deploy/oracle/container.py run  INSTANCE_OCID seed
    python3 deploy/oracle/container.py run  INSTANCE_OCID ai check
    python3 deploy/oracle/container.py run  INSTANCE_OCID verify-provider EMAIL
    python3 deploy/oracle/container.py copy INSTANCE_OCID mediconnect-2

INSTANCE_OCID is the container instance that you created in the console.
"""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time

WAIT_SECONDS = 600


def oci(*args):
    """Run Oracle's command-line tool and return its answer."""
    result = subprocess.run(["oci", *args], capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"oci {' '.join(args[:3])} failed:\n{result.stderr}")
    return json.loads(result.stdout)["data"] if result.stdout.strip() else None


def get_instance(instance_id):
    return oci("container-instances", "container-instance", "get", "--container-instance-id", instance_id)


def get_container(container_id):
    return oci("container-instances", "container", "get", "--container-id", container_id)


def create_like(source_id, name, command=None, fault_domain=None):
    """Create a container instance with the image, settings and network of another one."""
    source = get_instance(source_id)
    app = get_container(source["containers"][0]["container-id"])
    network = oci("network", "vnic", "get", "--vnic-id", source["vnics"][0]["vnic-id"])

    settings = dict(app["environment-variables"] or {})
    container = {"displayName": name, "imageUrl": app["image-url"], "environmentVariables": settings}
    if command:
        # The sample accounts need a password, but nobody signs in with it.
        settings["SEED_PASSWORD"] = secrets.token_urlsafe(24)
        container["command"] = ["flask"]
        container["arguments"] = ["--app", "app", *command]

    request = {
        "displayName": name,
        "compartmentId": source["compartment-id"],
        "availabilityDomain": source["availability-domain"],
        "faultDomain": fault_domain,
        "shape": source["shape"],
        "shapeConfig": {
            "ocpus": source["shape-config"]["ocpus"],
            "memoryInGBs": source["shape-config"]["memory-in-gbs"],
        },
        "containerRestartPolicy": "NEVER" if command else "ALWAYS",
        "containers": [container],
        "vnics": [{
            "subnetId": network["subnet-id"],
            "nsgIds": network["nsg-ids"] or [],
            "isPublicIpAssigned": bool(network["public-ip"]),
        }],
    }
    # Passed as a private file, because the settings hold passwords.
    with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
        json.dump({key: value for key, value in request.items() if value is not None}, file)
        file.flush()
        return oci("container-instances", "container-instance", "create", "--from-json", f"file://{file.name}")


def wait_until(check, what):
    for _ in range(WAIT_SECONDS // 5):
        answer = check()
        if answer:
            return answer
        time.sleep(5)
    sys.exit(f"Gave up waiting for {what}. Look at it in the console.")


def started(instance_id):
    instance = get_instance(instance_id)
    if instance["lifecycle-state"] == "FAILED":
        sys.exit(f"The container instance failed: {instance.get('lifecycle-details')}")
    return instance if instance["lifecycle-state"] in ("ACTIVE", "INACTIVE") else None


def print_logs(container_id):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "log")
        subprocess.run(["oci", "container-instances", "container", "retrieve-logs",
                        "--container-id", container_id, "--file", path], check=False)
        if os.path.exists(path):
            with open(path) as log:
                print(log.read())


def run(source_id, command):
    print(f"Running '{' '.join(command)}'. This takes a few minutes.")
    created = create_like(source_id, "mediconnect-command", command)
    try:
        instance = wait_until(lambda: started(created["id"]), "the container to start")
        container_id = instance["containers"][0]["container-id"]

        def finished():
            container = get_container(container_id)
            return container if container["lifecycle-state"] in ("INACTIVE", "FAILED") else None

        container = wait_until(finished, "the command to finish")
        print_logs(container_id)
        exit_code = container.get("exit-code")
        print("Finished." if exit_code == 0 else f"The command failed, exit code {exit_code}.")
    finally:
        # Deleted even after a failure, so that it does not keep costing money.
        oci("container-instances", "container-instance", "delete",
            "--container-instance-id", created["id"], "--force")
    sys.exit(0 if exit_code == 0 else 1)


def copy(source_id, name):
    # A different fault domain means different hardware, so one failure cannot stop both.
    used = get_instance(source_id)["fault-domain"]
    other = "FAULT-DOMAIN-2" if used != "FAULT-DOMAIN-2" else "FAULT-DOMAIN-1"
    created = create_like(source_id, name, fault_domain=other)
    instance = wait_until(lambda: started(created["id"]), "the container to start")
    network = oci("network", "vnic", "get", "--vnic-id", instance["vnics"][0]["vnic-id"])
    print(f"{name} is running in {other}. Add this backend to the load balancer: "
          f"{network['private-ip']}, port {port(source_id)}")


def port(source_id):
    app = get_container(get_instance(source_id)["containers"][0]["container-id"])
    return (app["environment-variables"] or {}).get("PORT", "8000")


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] not in ("run", "copy"):
        sys.exit(__doc__)
    if sys.argv[1] == "run":
        run(sys.argv[2], sys.argv[3:])
    else:
        copy(sys.argv[2], sys.argv[3])

import json
import logging
import shlex
import subprocess

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator


logger = logging.getLogger(__name__)

AWS_REGION = "ap-south-1"

ECS_CLUSTER = "bpay-etl-ecs-dev"
ECS_SERVICE = "bpay-etl-hop-service-dev"
ECS_CONTAINER = "bpay-etl-hop"

HOP_PROJECT = "card-rewards-etl"
WORKFLOW_PATH = "/files/workflows/replicated_to_unified.hwf"

EXECUTION_TIMEOUT_SECONDS = 7100


def execute_replicated_to_unified():

    logger.info("Finding running Hop ECS task.")

    list_command = [
        "aws", "ecs", "list-tasks",
        "--cluster", ECS_CLUSTER,
        "--service-name", ECS_SERVICE,
        "--desired-status", "RUNNING",
        "--region", AWS_REGION,
        "--output", "json",
    ]

    result = subprocess.run(
        list_command,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )

    task_arns = json.loads(result.stdout).get("taskArns", [])

    if not task_arns:
        raise RuntimeError(
            f"No running ECS task found for service {ECS_SERVICE}"
        )

    task_arn = task_arns[0]

    logger.info("Selected Hop ECS task: %s", task_arn)

    remote_command = (
        "set -euo pipefail; "
        "echo ECS_EXEC_OK; "
        f"/opt/hop/hop-run.sh -j {shlex.quote(HOP_PROJECT)} "
        f"-f {shlex.quote(WORKFLOW_PATH)}"
    )

    ecs_command = [
        "aws", "ecs", "execute-command",
        "--cluster", ECS_CLUSTER,
        "--task", task_arn,
        "--container", ECS_CONTAINER,
        "--interactive",
        "--command", f"/bin/bash -lc {shlex.quote(remote_command)}",
        "--region", AWS_REGION,
    ]

    command_string = shlex.join(ecs_command)

    logger.info(
        "Starting Replicated to Unified workflow through ECS Exec."
    )
    logger.info("Workflow path: %s", WORKFLOW_PATH)

    subprocess.run(
        [
            "script",
            "-q",
            "-e",
            "-c",
            command_string,
            "/dev/null",
        ],
        check=True,
        timeout=EXECUTION_TIMEOUT_SECONDS,
    )

    logger.info(
        "Replicated to Unified workflow execution completed successfully."
    )


with DAG(
    dag_id="replicated_to_unified_dag",
    description="Manually execute Replicated to Unified ETL through AWS ECS Exec",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "bpay-etl",
        "retries": 0,
    },
    tags=[
        "bpay-etl",
        "hop",
        "replicated",
        "unified",
        "ecs-exec",
    ],
) as dag:

    execute_replicated_to_unified_task = PythonOperator(
        task_id="execute_replicated_to_unified",
        python_callable=execute_replicated_to_unified,
        execution_timeout=timedelta(hours=2),
    )
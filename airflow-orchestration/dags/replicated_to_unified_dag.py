import base64
import json
import logging
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from airflow import DAG
from airflow.hooks.base import BaseHook
from airflow.operators.python import PythonOperator


logger = logging.getLogger(__name__)

HOP_CONNECTION_ID = "hop_server"

WORKFLOW_PATH = "/files/workflows/replicated_to_unified.hwf"

EXECUTION_TIMEOUT_SECONDS = 7100


def get_hop_connection_details():
    """Read Hop Server URL and credentials from Airflow connection."""

    connection = BaseHook.get_connection(HOP_CONNECTION_ID)

    base_url = connection.host.rstrip("/")

    if not base_url.startswith(("http://", "https://")):
        base_url = f"http://{base_url}"

    parsed = urlsplit(base_url)

    if connection.port:
        netloc = f"{parsed.hostname}:{connection.port}"
        if parsed.username:
            netloc = f"{parsed.username}:{parsed.password}@{netloc}"

        base_url = urlunsplit(
            (
                parsed.scheme,
                netloc,
                parsed.path,
                parsed.query,
                parsed.fragment,
            )
        )

    credentials = base64.b64encode(
        f"{connection.login}:{connection.password}".encode()
    ).decode()

    return base_url, credentials


def parse_hop_response(response_body):
    """Parse Hop Server JSON or XML response."""

    try:
        return json.loads(response_body)
    except json.JSONDecodeError:
        pass

    try:
        root = ET.fromstring(response_body)

        return {
            child.tag: child.text
            for child in root
        }

    except ET.ParseError:
        raise RuntimeError(
            f"Unable to parse Hop response: {response_body}"
        )


def execute_replicated_to_unified():

    base_url, credentials = get_hop_connection_details()

    # Hop Server REST API: execute workflow from server-side file.
    endpoint = f"{base_url}/hop/execWorkflow"

    parameters = {
        "workflow": WORKFLOW_PATH,
        "level": "Basic",
        "json": "Y",
    }

    url = f"{endpoint}?{urlencode(parameters)}"

    request = Request(
        url,
        headers={
            "Authorization": f"Basic {credentials}",
            "Accept": "application/json",
        },
        method="GET",
    )

    logger.info(
        "Starting Replicated to Unified workflow through Hop REST API."
    )
    logger.info("Workflow path: %s", WORKFLOW_PATH)

    try:
        with urlopen(
            request,
            timeout=EXECUTION_TIMEOUT_SECONDS,
        ) as response:

            status_code = response.status
            response_body = response.read().decode("utf-8")

    except HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")

        raise RuntimeError(
            f"Hop Server returned HTTP {error.code}: {error_body}"
        ) from error

    except URLError as error:
        raise RuntimeError(
            f"Unable to connect to Hop Server: {error}"
        ) from error

    logger.info("Hop HTTP Status: %s", status_code)
    logger.info("Hop Response: %s", response_body)

    if status_code != 200:
        raise RuntimeError(
            f"Hop workflow execution failed with HTTP {status_code}"
        )

    result = parse_hop_response(response_body)

    execution_result = str(result.get("result", "")).upper()
    message = result.get("message", "")

    if execution_result != "OK":
        raise RuntimeError(
            f"Replicated to Unified workflow failed: {message or result}"
        )

    logger.info(
        "Replicated to Unified workflow completed successfully: %s",
        message,
    )


with DAG(
    dag_id="replicated_to_unified_dag",
    description="Manually execute Replicated to Unified ETL through Apache Hop REST API",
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
        "rest-api",
    ],
) as dag:

    execute_replicated_to_unified_task = PythonOperator(
        task_id="execute_replicated_to_unified",
        python_callable=execute_replicated_to_unified,
        execution_timeout=timedelta(hours=2),
    )
"""specify workflow * commands — run, list, resume workflow executions."""

from __future__ import annotations

import typer

from .._console import console
from ..workflows.engine import WorkflowEngine

workflow_app = typer.Typer(
    name="workflow",
    help="Manage and execute workflow runs",
    add_completion=False,
)


def register(app: typer.Typer) -> None:
    """Register workflow commands on the root app."""
    app.add_typer(workflow_app, name="workflow")


def _require_specify_project() -> str:
    """Return project root path if within a spec-kit project."""
    from pathlib import Path

    project_root = Path.cwd()
    if (project_root / ".specify").is_dir():
        return str(project_root)
    console.print("[red]Error:[/red] Not a spec-kit project (no .specify/ directory)")
    console.print("Run this command from a spec-kit project root")
    raise typer.Exit(1)


@workflow_app.command("run")
def workflow_run(
    workflow_id: str = typer.Argument(..., help="Workflow ID or path to workflow YAML"),
    input_spec: list[str] = typer.Option(
        None, "--spec", "-s", help="Workflow input as key=value pairs (repeatable)"
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview step execution without invoking AI (no commands spawned, gates return COMPLETED)"
    ),
    run_id: str = typer.Option(None, "--run-id", help="Custom run ID (auto-generated if not provided)"),
):
    """Execute a workflow by ID or YAML path.

    Dry-run mode previews the resolved inputs, prompts, and commands that
    would be executed — without spawning any AI integration CLI or making
    AI API calls. Gates return COMPLETED immediately. Use this to verify
    workflow inputs before a live run.

    Examples:
        specify workflow run speckit --spec "spec=Build a kanban board"
        specify workflow run speckit --spec "spec=Build a kanban board" --dry-run
        specify workflow run ./my-workflow.yml --spec "input1=value1" --spec "input2=value2"
    """
    project_root = _require_specify_project()

    # Parse inputs
    inputs: dict[str, str] = {}
    if input_spec:
        for item in input_spec:
            if "=" in item:
                key, value = item.split("=", 1)
                inputs[key.strip()] = value.strip()

    engine = WorkflowEngine(project_root)

    try:
        definition = engine.load_workflow(workflow_id)
    except FileNotFoundError:
        console.print(f"[red]Error:[/red] Workflow not found: {workflow_id!r}")
        console.print("Run 'specify workflow list' to see installed workflows")
        raise typer.Exit(1)
    except ValueError as exc:
        console.print(f"[red]Error:[/red] Invalid workflow: {exc}")
        raise typer.Exit(1)

    errors = engine.validate(definition)
    if errors:
        console.print("[red]Workflow validation failed:[/red]")
        for err in errors:
            console.print(f"  • {err}")
        raise typer.Exit(1)

    console.print(f"\n[bold cyan]Running workflow:[/bold cyan] {definition.name or workflow_id}")
    console.print(f"[dim]Version: {definition.version}[/dim]")
    console.print(f"[dim]ID: {definition.id}[/dim]")
    if inputs:
        console.print(f"[dim]Inputs: {inputs}[/dim]")
    console.print()

    if dry_run:
        console.print("[bold yellow]DRY RUN — no AI invocation will occur[/bold yellow]\n")

    try:
        state = engine.execute(
            definition,
            inputs if inputs else None,
            run_id=run_id if run_id else None,
            dry_run=dry_run,
        )
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)
    except Exception as exc:
        console.print(f"[red]Workflow failed:[/red] {exc}")
        raise typer.Exit(1)

    if dry_run:
        status_color = "yellow"
        console.print(f"\n[{status_color}]Status: {state.status.value}[/{status_color}] (dry-run)")
        console.print("[dim]Run without --dry-run to execute for real.[/dim]")
        # Print dry-run step outputs so the user sees rendered command details
        if state.status.value == "completed":
            for step_id, step_data in state.step_results.items():
                output = step_data.get("output", {})
                if output.get("dry_run"):
                    msg = output.get("message", "")
                    if msg:
                        console.print(f"\n[bold cyan]Step:[/bold cyan] {step_id}")
                        console.print(msg)
    else:
        status_color_map = {
            "completed": "green",
            "paused": "yellow",
            "failed": "red",
            "aborted": "red",
        }
        status_color = status_color_map.get(state.status.value, "white")
        console.print(f"\n[{status_color}]Status: {state.status.value}[/{status_color}]")
        if state.status.value == "paused":
            console.print(f"[dim]Run ID: {state.run_id}[/dim]")
            console.print(f"[dim]Resume with: specify workflow resume {run_id}[/dim]")


@workflow_app.command("list")
def workflow_list():
    """List all workflow runs for this project."""
    project_root = _require_specify_project()

    engine = WorkflowEngine(project_root)
    runs = engine.list_runs()

    if not runs:
        console.print("[yellow]No workflow runs found.[/yellow]")
        console.print("Run a workflow with: specify workflow run <workflow-id>")
        return

    from rich.table import Table

    table = Table(title="Workflow Runs")
    table.add_column("Run ID", style="cyan")
    table.add_column("Workflow ID", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Started", style="dim")
    table.add_column("Last Updated", style="dim")

    for run in sorted(runs, key=lambda r: r.get("updated_at", ""), reverse=True):
        status = run.get("status", "?")
        status_color = {"completed": "green", "paused": "yellow", "failed": "red", "aborted": "red"}.get(
            status, "white"
        )
        table.add_row(
            run.get("run_id", "?"),
            run.get("workflow_id", "?"),
            f"[{status_color}]{status}[/{status_color}]",
            run.get("created_at", "?")[:19] if run.get("created_at") else "?",
            run.get("updated_at", "?")[:19] if run.get("updated_at") else "?",
        )

    console.print(table)
    console.print(f"\n[dim]{len(runs)} run(s) found[/dim]")


@workflow_app.command("resume")
def workflow_resume(
    run_id: str = typer.Argument(..., help="Run ID to resume"),
):
    """Resume a paused or failed workflow run."""
    project_root = _require_specify_project()

    engine = WorkflowEngine(project_root)

    try:
        state = engine.resume(run_id)
    except FileNotFoundError:
        console.print(f"[red]Error:[/red] Run not found: {run_id!r}")
        console.print("Run 'specify workflow list' to see available runs")
        raise typer.Exit(1)
    except ValueError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)
    except Exception as exc:
        console.print(f"[red]Resume failed:[/red] {exc}")
        raise typer.Exit(1)

    status_color_map = {
        "completed": "green",
        "paused": "yellow",
        "failed": "red",
        "aborted": "red",
    }
    status_color = status_color_map.get(state.status.value, "white")
    console.print(f"\n[{status_color}]Status: {state.status.value}[/{status_color}]")
    console.print(f"[dim]Run ID: {state.run_id}[/dim]")
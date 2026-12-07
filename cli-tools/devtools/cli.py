import click

from devtools.commands.audit_cmd import repo
from devtools.commands.backlog_cmd import backlog
from devtools.commands.dev_cmd import (
    correction,
    decision,
    development,
    findings,
    gate,
    unit,
    workspace,
)
from devtools.commands.eval_cmd import eval_group
from devtools.commands.init_cmd import baseline, config, context, plan, skills, workitem
from devtools.commands.int_cmd import integration
from devtools.commands.learn_cmd import learn_group
from devtools.commands.list_cmd import list_cmd
from devtools.commands.multirepo_cmd import multirepo
from devtools.commands.policy_cmd import policy
from devtools.commands.promote import promote
from devtools.commands.qa_cmd import qa_group
from devtools.commands.run_cmd import run
from devtools.commands.scaffold import scaffold
from devtools.commands.secrets_cmd import secrets
from devtools.commands.stack_cmd import capabilities, project, stack
from devtools.commands.sync import sync
from devtools.commands.validate import validate


@click.group()
@click.version_option(package_name="devtools")
def main() -> None:
    """DevTools CLI — gestiona artefactos de automatización IA (skills, agentes, prompts)."""


main.add_command(sync)
main.add_command(scaffold)
main.add_command(validate)
main.add_command(list_cmd, name="list")
main.add_command(promote)
main.add_command(run)
main.add_command(policy)
main.add_command(secrets)
main.add_command(stack)
main.add_command(project)
main.add_command(capabilities)
main.add_command(workitem)
main.add_command(baseline)
main.add_command(context)
main.add_command(plan)
main.add_command(skills)
main.add_command(config)
main.add_command(backlog)
main.add_command(multirepo)
for _group in (workspace, unit, gate, findings, decision, correction, development, integration,
               qa_group, learn_group, eval_group, repo):
    main.add_command(_group)

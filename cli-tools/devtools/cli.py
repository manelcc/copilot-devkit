import click

from devtools.commands.sync import sync
from devtools.commands.scaffold import scaffold
from devtools.commands.validate import validate
from devtools.commands.list_cmd import list_cmd
from devtools.commands.promote import promote
from devtools.commands.run_cmd import run
from devtools.commands.policy_cmd import policy
from devtools.commands.secrets_cmd import secrets
from devtools.commands.stack_cmd import capabilities, project, stack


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

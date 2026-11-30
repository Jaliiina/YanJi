"""Programmer agent: fill AnalysisProgram.code for a frozen spec."""

from .roles import ROLES


def role():
    return ROLES["programmer"]


def generate(program, datasets, objective, feedback="", preparation=(), upstream=None, frames=None):
    from ..adaptive import generate as generate_code

    return generate_code(
        program,
        datasets,
        objective,
        feedback=feedback,
        preparation=preparation,
        upstream=upstream,
        frames=frames,
    )

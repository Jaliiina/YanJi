"""Design reviewer agent: fidelity check before codegen."""

from .roles import ROLES


def role():
    return ROLES["design_reviewer"]


def review(plan, objective, datasets, study=None, confirmed_plan=None):
    from ..adaptive import review_design

    return review_design(plan, objective, datasets, study=study, confirmed_plan=confirmed_plan)

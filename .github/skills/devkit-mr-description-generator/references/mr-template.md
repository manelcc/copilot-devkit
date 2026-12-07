# MR/PR Description Template

## Que hace
- {{SUMMARY_OF_CHANGES}}

## Por que
- {{PROBLEM_OR_VALUE}}

## Como probar
### Precondiciones
- {{PRECONDITIONS}}

### Pasos
1. {{TEST_STEP_1}}
2. {{TEST_STEP_2}}

### Resultado esperado
- {{EXPECTED_RESULT}}

## Checklist
- [ ] Rama creada desde `develop` actualizado
- [ ] Commits atomicos y semanticos
- [ ] Build/Test en verde
- [ ] Riesgos y limitaciones documentados
- [ ] Documentacion actualizada si aplica
{{GITLAB_CHECKLIST_ITEM}}

## Referencias GitLab
- Work item: [{{GITLAB_PROJECT_SLUG}}#{{GITLAB_ISSUE_IID}}]({{GITLAB_WORK_ITEM_URL}})
- {{GITLAB_RELATIONSHIP_ACTION}}

## Referencias de la rama
- Branch: `{{BRANCH}}`
- Base: `develop`
- Commits: `{{COMMIT_RANGE}}`

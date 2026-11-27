# Arena Cup

MVP em Streamlit para inscrição individual de atletas, sorteio automático de equipes,
sorteio de confrontos e apostas com pontos virtuais.

## Executar

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

## Fluxo

1. Cada estudante cria um cadastro básico individual, informando nome, gênero e ano do curso.
2. As inscrições ficam abertas até **29/11/2026 às 15:30**.
3. Às **18:00 de 29/11/2026**, o app sorteia automaticamente 8 equipes com exatamente
   8 atletas, totalizando 64 participantes. Cada equipe terá pelo menos 2 mulheres e
   2 homens. O sorteio distribui participantes das quatro turmas para evitar a concentração
   de uma única turma. O capitão de cada equipe também é escolhido aleatoriamente.
   Caso não haja participantes suficientes para a composição completa, o sorteio forma o
   maior número possível de equipes com até 8 atletas e ajusta a composição mínima de
   gênero conforme a disponibilidade.
   Não há limite máximo de inscrições. Havendo mais participantes que vagas oficiais,
   o administrador pode completar e ajustar os times manualmente após o sorteio.
4. O mesmo sorteio cria automaticamente a chave eliminatória simples de oito equipes:
   quartas, semifinais, terceiro lugar e final.
5. Apostadores identificam-se e usam um saldo inicial de 1.000 pontos virtuais.
6. Em **Painel administrativo**, entre com a senha configurada e lance os resultados.

Na área administrativa, após o sorteio, é possível baixar as equipes e os jogos em arquivos
HTML preparados para impressão ou para salvar como PDF pelo navegador.
Se houver menos de 64 inscritos, o painel alerta a organização e exibe a quantidade atual ou
estimada de pessoas por equipe para orientar os ajustes manuais.

Antes do sorteio, somente o administrador visualiza a relação completa de inscritos.
Após o sorteio, a tela principal exibe as equipes formadas, seus integrantes e os
confrontos; cada competidor também vê em destaque a equipe em que caiu.
Em produção, os cadastros e o resultado do sorteio são mantidos no PostgreSQL do Neon
para serem compartilhados entre as sessões dos participantes. Configure a variável
`DATABASE_URL` no Render com a connection string do Neon. Sem `DATABASE_URL`, o app
usa SQLite local no arquivo definido por `ARENA_DATABASE_PATH`.

A interface usa uma identidade visual de competição de handebol, com painel do torneio,
cards das equipes, capitão em destaque, indicadores de atletas/confrontos e confrontos
organizados em uma chave visual.

O regulamento completo fica disponível na tela inicial e na página **Regulamento**,
sem exigir inscrição ou login. Competidores criam uma conta com nome completo e senha,
entram no sistema e escolhem entre realizar a inscrição ou acessar as apostas. A conta
impede que o mesmo competidor faça duas inscrições.

O regulamento considera estudantes do 1º, 2º, 3º e 4º ano de Educação Física, partidas
de 10 minutos corridos e desempate por tiros de 7 metros. A relação de atletas fica
bloqueada depois do sorteio para preservar a composição das equipes.

Após o sorteio, a opção **Inscrição** é substituída por **Resultados**, que exibe as equipes,
os capitães e a distribuição por turma. Os resultados administrativos liquidam as apostas e
ficam no log de auditoria.

Antes de publicar, configure a variável de ambiente `ADMIN_PASSWORD` com uma senha
forte. O app não possui uma senha administrativa padrão: se essa variável não estiver
configurada, o painel administrativo permanecerá bloqueado.

Para configurar o Neon:

1. No Neon, copie a connection string PostgreSQL do projeto.
2. No Render, abra **Environment** e crie `DATABASE_URL` com essa string.
3. Faça um novo deploy; as tabelas `participants` e `app_state` serão criadas
   automaticamente na primeira inicialização.

> Este MVP é demonstrativo: não processa dinheiro real e não deve ser usado para ocultar
> manipulação de resultados. Qualquer correção de resultado deve ser justificada e auditada.

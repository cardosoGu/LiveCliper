# Como contribuir

Abra uma issue antes de mudanças grandes, para combinar o caminho.

## Rodar os testes

```bash
uv sync
uv run pytest -q
```

Os testes não usam rede nem Discord. Os que dependem de ffmpeg e fontes são pulados se eles não
estiverem instalados (o GitHub Actions roda todos).

## Regras

- Nada é publicado sem a aprovação do admin.
- Textos para o usuário, comentários, documentação e commits em português
  (`feat:`, `fix:`, `docs:`, `test:`).
- Código novo que fala com o mundo externo precisa de um ponto de injeção, para ser testado sem rede.
- Mudou o que o usuário vê? Atualize `docs/como-funciona.md` (e o README, se mudar o uso).

Os detalhes de arquitetura estão em [CLAUDE.md](CLAUDE.md) e [docs/como-funciona.md](docs/como-funciona.md).

## Direitos sobre as contribuições

O projeto é distribuído sob a [PolyForm Noncommercial 1.0.0](LICENSE.md) e só o autor, Cardoso,
pode explorá-lo comercialmente. Ao enviar uma contribuição (pull request, patch ou trecho de
código), você:

1. declara que ela é sua ou que tem o direito de enviá-la;
2. concede a Cardoso uma licença mundial, perpétua, irrevogável, gratuita e sublicenciável para
   usar, modificar, distribuir e licenciar a contribuição, **inclusive comercialmente** e sob
   outros termos;
3. concorda que ela seja distribuída no projeto sob a licença atual.

Você continua dono do que escreveu.

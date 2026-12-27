# -*- coding: utf-8 -*-
"""
teste_interface.py  -  confere a interface sem abrir janela.

    python teste_interface.py [pasta para manter os arquivos]

Parte 1: o nucleo, de ponta a ponta, num video sintetico: cria o projeto,
acha as arenas, prepara o config, le, grava a rodada, le o parecer e roda a
conferencia, tudo pelos mesmos caminhos que a janela usa.
Parte 2: os textos (toda chave usada existe em todos os idiomas).
Parte 4: papel do video, copia de arenas, pendencias, grupos de medidas,
limites do disco, nao localizados e treino pela janela (interface 0.5.0).
Parte 5: interface 0.6.0 (ponto de partida da placa de 150 mm, cortes,
parecer, arenas pela razao placa/disco, medidas por hora, serie completa,
Parar, tela Ler limpa).
Parte 3: a janela e montada com um tkinter de mentira. Isso pega nome errado e
chamada quebrada no codigo da janela; NAO confere aparencia nem o mouse, que
so se veem abrindo o programa de verdade.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import types

AQUI = os.path.dirname(os.path.abspath(__file__))
INTERFACE = os.path.normpath(os.path.join(AQUI, "..", "interface"))
sys.path.insert(0, AQUI)
sys.path.insert(0, INTERFACE)

FEITOS = []


def exige(passo, condicao, detalhe=""):
    if not condicao:
        print("FALHOU: %s %s" % (passo, detalhe))
        raise SystemExit(1)
    FEITOS.append(passo)
    print("ok   %s" % passo)


def rodar(N, tarefas):
    avisos = []
    exe = N.Executor(lambda tipo, dado: avisos.append((tipo, dado)))
    exe.rodar(tarefas)
    exe.esperar(900)
    falhas = [d for t, d in avisos if t == "acabou"]
    texto = "\n".join(str(d) for t, d in avisos if t == "linha")
    return (falhas[0] if falhas else -1), texto, avisos


def parte_nucleo(base):
    import nucleo as N
    import video_sintetico
    video = os.path.join(base, "video_teste.mp4")
    video_sintetico.gerar(video, n=600)
    pasta = os.path.join(base, "projeto")
    arq = N.criar_projeto(pasta, {"nome": "meu ensaio", "titulo": "Teste"})
    proj = N.abrir_projeto(arq)
    exige("projeto criado com pastas e tabela vazia",
          proj["nome"] == "meu_ensaio" and os.path.isdir(proj["configs"])
          and N.ler_mapa(proj) == [])
    try:
        N.criar_projeto(pasta, {"nome": "x"})
        repetiu = False
    except N.Erro as exc:
        repetiu = exc.chave == "erro_projeto_existe"
    exige("projeto existente nao e sobrescrito", repetiu)

    linhas = [N.linha_de_video(video, sessao=1, grupo="Testemunha")]
    N.gravar_mapa(proj["mapa"], linhas)
    lidas = N.ler_mapa(proj)
    exige("tabela das filmagens gravada e relida",
          len(lidas) == 1 and lidas[0]["grupo"] == "Testemunha" and lidas[0]["usar"])
    with open(proj["mapa"], encoding="utf-8") as fh:
        cab_antes = fh.readline().strip()
    exige("tabela sem modelo proprio grava as mesmas colunas de antes",
          cab_antes == "usar;sessao;grupo;nome;caminho", cab_antes)
    try:
        N.gravar_mapa(proj["mapa"], linhas + linhas)
        barrou = False
    except N.Erro:
        barrou = True
    exige("nome de filmagem repetido e barrado", barrou)
    N.gravar_mapa(proj["mapa"], linhas)
    linha = lidas[0]

    exige("antes das arenas a filmagem aparece como pendente",
          "falta_arenas" in N.situacao(proj, linha)["faltas"])
    falhas, texto, avisos = rodar(N, [N.tarefa_arena(proj, linha)])
    cam = N.caminho_config(proj, linha["nome"])
    exige("arenas detectadas pela fila de tarefas", falhas == 0 and os.path.exists(cam), texto[-400:])
    exige("a linha de comando da tarefa fica registrada",
          any(t == "comando" and "agrimip_motor.py" in d and " arena " in d for t, d in avisos))

    cfg = N.ler_config(cam)
    arenas = N.arenas_do_config(cfg)
    exige("duas arenas com disco lidas do config",
          len(arenas) == 2 and all(a["disco"] for a in arenas))
    i, parte = N.achar_arena(arenas, arenas[0]["x"] + arenas[0]["raio"] * 0.5, arenas[0]["y"])
    j, parte_d = N.achar_arena(arenas, arenas[1]["disco"]["x"], arenas[1]["disco"]["y"])
    k, parte_b = N.achar_arena(arenas, arenas[0]["x"] + arenas[0]["raio"] * 0.97, arenas[0]["y"])
    exige("clique acha placa, disco e borda",
          (i, parte) == (0, "placa") and (j, parte_d) == (1, "disco") and (k, parte_b) == (0, "borda"),
          str((i, parte, j, parte_d, k, parte_b)))
    exige("clique fora nao acha nada", N.achar_arena(arenas, -500, -500) == (None, None))
    volta = N.arenas_do_config(N.arenas_para_config(cfg, list(reversed(arenas))))
    exige("arenas voltam ao config na mesma ordem e posicao",
          [(a["x"], a["y"], a["raio"]) for a in volta] == [(a["x"], a["y"], a["raio"]) for a in arenas])

    proj = N.salvar_projeto(arq, {"diametro_placa_mm": "60", "escala_por": "placa",
                                  "n_esperado": "3", "n_arenas": "2",
                                  "cena_inicial_min": "0", "ordem_grupos": "Testemunha, A"})
    exige("projeto salvo com numeros e lista",
          proj["diametro_placa_mm"] == 60.0 and proj["n_esperado"] == 3
          and proj["ordem_grupos"] == ["Testemunha", "A"])
    exige("sem modelo a leitura fica barrada",
          N.situacao(proj, linha)["faltas"] == ["falta_modelo"], str(N.situacao(proj, linha)))
    proj3 = dict(proj, n_arenas=3)
    exige("numero de arenas diferente do declarado e acusado",
          "falta_n_arenas" in N.situacao(proj3, linha)["faltas"])
    parte_modelo_por_filmagem(N, arq, proj, linha, cam, linhas)

    cam, faltas = N.preparar_config(proj, linha["nome"], sem_classificador=True)
    cfg = N.ler_config(cam)
    exige("config preparado: escala automatica, projeto na auditoria, sem modelo declarado",
          faltas == [] and cfg["escala_automatica"] is True and cfg["mm_por_pixel"] is None
          and cfg["usar_classificador"] is False and cfg["n_esperado"] == 3
          and cfg["auditoria"]["projeto"] == "meu_ensaio", str(faltas))
    exige("config preparado leva o numero de insetos a cada arena",
          all(a.get("n_esperado") == 3 for a in cfg["arenas"]), str(cfg["arenas"]))

    rodada = "rodada_1"
    N.gravar_rodada(proj, rodada, [linha["nome"]], {"de": ""})
    falhas, texto, _a = rodar(N, [N.tarefa_leitura(proj, linha, rodada, "tudo")])
    pasta_film = N.pasta_da_filmagem(proj, rodada, linha["nome"])
    exige("leitura completa pela fila de tarefas",
          falhas == 0 and os.path.exists(os.path.join(pasta_film, "video_teste_por_placa.xlsx")),
          texto[-600:])
    exige("a rodada aparece na lista", N.rodadas(proj) == [rodada])
    parecer = N.ler_parecer(proj, rodada, linha["nome"])
    exige("parecer lido da planilha",
          len(parecer) >= 5 and all(set(r) == {"item", "valor", "criterio", "veredito"} for r in parecer))
    det = next((r for r in parecer if r["item"].startswith("taxa de deteccao")), {})
    exige("parecer da janela traz a taxa de deteccao e o corte do config de partida",
          det.get("valor") not in (None, "") and det.get("criterio") == ">= 40%", str(det))
    falhas, texto, _a = rodar(N, [N.tarefa_conferencia("teto", proj, rodada),
                                  N.tarefa_conferencia("quadros", proj, rodada),
                                  N.tarefa_conferencia("folha", proj, rodada),
                                  N.tarefa_conferencia("parados", proj, rodada, linha["nome"])])
    exige("teto, quadros, folha e parados rodam sobre a rodada da interface",
          falhas == 0, texto[-800:])
    arqs = [os.path.basename(a) for a in N.arquivos_da_filmagem(proj, rodada, linha["nome"])]
    exige("arquivos da filmagem listados",
          "video_teste_metricas.xlsx" in arqs and "video_teste_parados.csv" in arqs, str(arqs))
    falhas, texto, _a = rodar(N, [N.tarefa_leitura(proj, linha, rodada, "conferir", segundos=3)])
    exige("video de conferencia gravado",
          falhas == 0 and os.path.exists(os.path.join(pasta_film, "video_teste_conferencia.mp4")),
          texto[-400:])

    # todos os comandos e todas as opcoes passam pelo montador
    cheio = dict(traj="t.csv", segundos=5, n=4, inicio_min=1, duracao_min=2, processos=2,
                 calibrar=3, janela_min=10, threads=1, de=20, ate="260", a_cada="30",
                 ler="10", amostra_no="meio", cena_inicio="10", sem_mapas=True,
                 mapas_por_janela=True)
    usadas = set()
    for cmd in N.COMANDOS:
        args = N.montar_comando(cmd, video, cam, pasta_film, **cheio)
        usadas |= {a for a in args if a.startswith("--")}
        exige("comando %s montado" % cmd, args[1] == cmd and args[2] == video)
    exige("todas as opcoes do motor alcancaveis pela interface",
          usadas == {f for _k, f, _t in N.OPCOES}, str({f for _k, f, _t in N.OPCOES} - usadas))
    import argparse                                            # as flags existem no motor?
    fonte = open(N.MOTOR, encoding="utf-8").read()
    exige("toda flag da interface existe no motor",
          all(('"%s"' % f) in fonte for _k, f, _t in N.OPCOES))
    exige("os nove comandos sao os do motor",
          all(('"%s"' % c) in fonte for c in N.COMANDOS) and len(N.COMANDOS) == 9)
    try:
        N.montar_comando("tudo", video, cam, pasta_film, a_cada="30")
        passou = True
    except N.Erro as exc:
        passou = exc.chave != "erro_amostragem"
    exige("amostragem pela metade e barrada", not passou)
    falhas, texto, _a = rodar(N, [("info", N.montar_comando("info", video), None)])
    exige("comando avulso (info) roda", falhas == 0 and "quadros" in texto, texto[-300:])
    falhas, texto, _a = rodar(N, [("falha", N.montar_comando("tudo", video + "_nao_existe"), None)])
    exige("falha de um comando e contada", falhas == 1)
    return arq, video


def parte_textos():
    import nucleo as N
    T = N.Textos("pt")
    tudo = {k: v for k, v in T.tudo.items() if not k.startswith("_")}
    exige("todo texto existe em todos os idiomas",
          all(all(v.get(i) for i in T.idiomas()) for v in tudo.values()))
    fonte = open(os.path.join(INTERFACE, "agrimip_track.py"), encoding="utf-8").read()
    fonte_n = open(os.path.join(INTERFACE, "nucleo.py"), encoding="utf-8").read()
    usadas = set(re.findall(r'T\("([a-z0-9_]+)"', fonte)) - {"ajuda_", "campo_", "col_", "op_", "dlg_", "onde_", "passo_", "tela_", "papel_",
               "grupo_med_", "tr_passo_", "col_tr_", "campo_tr_", "erro_"}
    usadas |= set(re.findall(r'"((?:bt|aba|treino|estado|log|falta|erro)_[a-z0-9_]+)"', fonte + fonte_n))
    usadas |= {"campo_" + c for c in ("titulo diametro_placa_mm diametro_disco_mm escala_por "
                                        "n_esperado n_arenas cena_inicial_min trecho_de_min "
                                        "trecho_ate_min ordem_grupos modelo rodada").split()}
    usadas |= {"op_" + k for k, _f, _t in N.OPCOES} | {"ajuda_" + c for c in N.COMANDOS}
    usadas |= {"col_" + c for c in "usar sessao grupo nome situacao item valor criterio veredito".split()}
    usadas |= {"dlg_grupo", "dlg_sessao"}
    usadas |= {"papel_" + (c or "nenhum") for c in N.PAPEIS}
    usadas |= {"grupo_med_" + g for g, _c in N.GRUPOS_MEDIDAS}
    usadas |= {"tr_passo_" + c for c in N.PASSOS_TREINO}
    usadas |= {"col_tr_" + c for c in ("corte recall precisao recall_disco recall_borda "
                                        "recall_chao dif_recall_grupos").split()}
    usadas |= {"campo_tr_" + c for c in "instantes nome corte autor especie estagio".split()}
    usadas |= {"erro_tr_sem_filmagens", "erro_tr_sem_arenas", "copia_tamanho_diferente",
               "col_papel", "col_modelo"}
    usadas |= set(re.findall(r'"(pend_[a-z_]+)"', fonte + fonte_n))
    passos = re.findall(r'"([a-z]+)"', re.search(r"PASSOS = \((.*?)\)", fonte, re.S).group(1))
    usadas |= {"passo_" + c for c in passos} | {"tela_" + c for c in passos}
    faltam = sorted(k for k in usadas if k not in tudo)
    exige("toda chave de texto usada existe", not faltam, str(faltam))
    exige("nenhum texto com travessao",
          not re.search(u"[—–]", json.dumps(tudo, ensure_ascii=False)))
    T2 = N.Textos("en")
    exige("troca de idioma muda o texto", T("passo_ler") != T2("passo_ler"))


class _Var:
    def __init__(self, value=None, **_k):
        self._v = "" if value is None else value

    def get(self):
        return self._v

    def set(self, v):
        self._v = v


class _W:
    PADRAO = {"winfo_children": [], "curselection": (), "selection": (), "get_children": (),
              "winfo_width": 900, "winfo_height": 600, "askyesno": True,
              "winfo_screenwidth": 1366, "winfo_screenheight": 768,
              "winfo_rootx": 10, "winfo_rooty": 10}

    def __init__(self, *_a, **_k):
        pass

    def __getattr__(self, nome):
        if nome.startswith("__"):
            raise AttributeError(nome)
        valor = _W.PADRAO.get(nome)
        return lambda *a, **k: valor


def _tk_de_mentira():
    tk = types.ModuleType("tkinter")
    for nome in ("Tk", "Toplevel", "Menu", "Text", "Listbox", "Canvas"):
        setattr(tk, nome, type(nome, (_W,), {}))
    tk.StringVar = tk.BooleanVar = _Var
    ttk = types.ModuleType("tkinter.ttk")
    for nome in ("Frame", "Label", "Button", "Entry", "Combobox", "Checkbutton", "Notebook",
                 "Treeview", "LabelFrame", "Panedwindow", "Scrollbar"):
        setattr(ttk, nome, type(nome, (_W,), {}))
    caixas = {}
    for nome in ("filedialog", "messagebox", "simpledialog"):
        m = types.ModuleType("tkinter." + nome)
        m.__getattr__ = lambda n: (lambda *a, **k: None)
        caixas[nome] = m
        setattr(tk, nome, m)
        sys.modules["tkinter." + nome] = m
    tk.ttk = ttk
    sys.modules["tkinter"] = tk
    sys.modules["tkinter.ttk"] = ttk
    falso = types.ModuleType("PIL.ImageTk")
    falso.PhotoImage = lambda img: img
    sys.modules["PIL.ImageTk"] = falso
    import PIL
    PIL.ImageTk = falso


def parte_modelo_por_filmagem(N, arq, proj, linha, cam, linhas):
    """Coluna "modelo" de filmagens.csv: vazia nao muda nada; cheia, vale."""
    nc = lambda c: os.path.normcase(os.path.normpath(os.path.abspath(c)))  # noqa
    base = os.path.dirname(arq)
    m_proj = os.path.join(base, "modelos", "do_projeto.npz")
    m_film = os.path.join(base, "modelos", "da_filmagem.npz")
    for m in (m_proj, m_film):
        open(m, "wb").close()
    cfg0 = N.ler_config(cam)
    projm = dict(proj, modelo=m_proj)
    sem = N.aplicar_projeto(cfg0, projm)
    vazia = N.aplicar_projeto(cfg0, projm, linha=dict(linha, modelo=""))
    # desde a 0.6.0 a linha da tabela poe o caminho do video na auditoria; o resto e igual
    tira = lambda r: ({k: v for k, v in r[0].items() if k != "auditoria"}, r[1])  # noqa
    exige("filmagem sem modelo proprio sai igual a antes",
          tira(sem) == tira(vazia) and nc(sem[0]["classificador_npz"]) == nc(m_proj)
          and sem[1] == [], str(sem[1]))
    N.gravar_mapa(proj["mapa"], [dict(linha, modelo="modelos/da_filmagem.npz")])
    with open(proj["mapa"], encoding="utf-8") as fh:
        cab = fh.readline().strip()
    relida = N.ler_mapa(proj)[0]
    exige("modelo proprio vai e volta na tabela, com a coluna nova",
          cab == "usar;sessao;grupo;nome;caminho;modelo"
          and relida["modelo"] == "modelos/da_filmagem.npz", cab)
    cfgf, faltasf = N.aplicar_projeto(cfg0, projm, linha=relida)
    exige("modelo da filmagem vale no lugar do modelo do projeto",
          nc(cfgf["classificador_npz"]) == nc(m_film) and faltasf == [], str(faltasf))
    camp, _f = N.preparar_config(projm, linha["nome"])
    exige("preparar o config acha sozinho o modelo da filmagem na tabela",
          nc(N.ler_config(camp)["classificador_npz"]) == nc(m_film))
    ruim = dict(relida, modelo="modelos/nao_existe.npz")
    exige("modelo proprio que nao existe e acusado com aviso proprio",
          N.situacao(projm, ruim)["faltas"] == ["falta_modelo_filmagem"],
          str(N.situacao(projm, ruim)["faltas"]))
    N.gravar_mapa(proj["mapa"], linhas)
    for m in (m_proj, m_film):
        os.remove(m)
    with open(proj["mapa"], encoding="utf-8") as fh:
        cab = fh.readline().strip()
    exige("voltar ao modelo do projeto devolve a tabela de antes",
          cab == "usar;sessao;grupo;nome;caminho" and N.ler_mapa(proj)[0]["modelo"] == "")


def parte_lista_de_modelos(j, arq, N):
    """Lista dos modelos da aba Projeto: acha, preenche, salva e devolve."""
    import re
    base = os.path.dirname(arq)
    app = os.path.join(base, "_app_modelos")
    loc = os.path.join(base, "_app_local", "modelos")
    for pasta, nome in ((app, "publico.npz"), (os.path.join(loc, "sub"), "meu.npz"),
                        (os.path.join(base, "modelos"), "do_projeto.npz"),
                        (os.path.join(base, "versoes", "v1"), "modelo.npz")):
        os.makedirs(pasta, exist_ok=True)
        open(os.path.join(pasta, nome), "wb").close()
    open(os.path.join(app, "leia.txt"), "w").close()
    antes = N.PASTAS_DE_MODELOS
    N.PASTAS_DE_MODELOS = [("aplicativo", app), ("local", loc)]
    try:
        achados = N.listar_modelos(arq)
        exige("lista de modelos acha os .npz do aplicativo, do local, do projeto e das "
              "versoes, e ignora outros arquivos",
              [(o, r) for o, r, _c in achados] == [("aplicativo", "publico.npz"),
                                                   ("local", "sub/meu.npz"),
                                                   ("projeto", "do_projeto.npz"),
                                                   ("versao", "v1/modelo.npz")], str(achados))
        T = N.Textos("pt")
        tudo = json.load(open(N.ARQ_TEXTOS, encoding="utf-8"))
        exige("todo lugar de modelo tem nome nos dois idiomas",
              all("onde_" + o in tudo and all(tudo["onde_" + o].get(i) for i in ("pt", "en"))
                  for o in ("aplicativo", "local", "projeto", "versao")))
        rotulos = j._atualizar_lista_modelos()
        j.var_lista_modelos.set(rotulos[1])
        escolhido = j._modelo_da_lista()
        exige("escolher na lista preenche o campo do modelo",
              escolhido == achados[1][2] and j.var_proj["modelo"].get() == achados[1][2])
        modelo_antes = j.proj.get("modelo") or ""
        j._salvar_projeto()
        _cfg, faltas = N.aplicar_projeto({}, j.proj)
        exige("modelo da lista fica salvo no projeto e deixa de faltar",
              os.path.normcase(os.path.abspath(j.proj["modelo"]))
              == os.path.normcase(os.path.abspath(achados[1][2])) and "falta_modelo" not in faltas,
              "%s %s" % (j.proj.get("modelo"), faltas))
        j._atualizar_lista_modelos()
        exige("ao reabrir a lista, o modelo do projeto aparece marcado",
              j.var_lista_modelos.get() == rotulos[1], j.var_lista_modelos.get())
        j.var_proj["modelo"].set(modelo_antes)
        j._salvar_projeto()
        j._definir_modelo()
        _W.PADRAO["selection"] = ("0",)
        try:
            j._definir_modelo()
            abriu = True
        except Exception as exc:                                  # noqa
            abriu = exc
        finally:
            _W.PADRAO["selection"] = ()
        exige("janela de definir modelo monta com uma filmagem selecionada", abriu is True, str(abriu))
        j._modelo_nas_selecionadas([0], achados[1][2])
        exige("definir modelo grava o modelo na filmagem e a tabela mostra o nome",
              j.linhas[0]["modelo"] == "_app_local/modelos/sub/meu.npz"
              and j._texto_modelo(j.linhas[0]) == "meu.npz"
              and N.ler_mapa(j.proj)[0]["modelo"] == "_app_local/modelos/sub/meu.npz",
              str(j.linhas[0]))
        j._modelo_nas_selecionadas([0], "")
        exige("modelo do projeto limpa o modelo da filmagem",
              j.linhas[0]["modelo"] == "" and N.ler_mapa(j.proj)[0]["modelo"] == ""
              and j._texto_modelo(j.linhas[0]) == N.Textos("pt")("modelo_do_projeto"))
        mot = open(N.MOTOR, encoding="utf-8").read()
        exige("titulo leva a versao do programa lida do motor",
              N.versao_motor() == re.search(r'^VERSAO = "([^"]+)"', mot, re.M).group(1))
    finally:
        N.PASTAS_DE_MODELOS = antes


def parte_janela(arq, video):
    _tk_de_mentira()
    import nucleo as N
    pref = os.path.join(os.path.dirname(arq), "_pref_teste.json")
    N.ARQ_PREFERENCIAS = pref
    import agrimip_track as A
    j = A.Janela()
    exige("janela montada sem projeto", j.proj is None)
    j._abrir(arq)
    exige("janela abre o projeto e preenche o formulario",
          j.proj["nome"] == "meu_ensaio" and j.var_proj["diametro_placa_mm"].get() == 60.0
          and len(j.linhas) == 1)
    parte_lista_de_modelos(j, arq, N)
    j._idioma("en")
    exige("troca de idioma remonta a janela e mantem o projeto",
          j.T.idioma == "en" and j.proj is not None and json.load(open(pref))["idioma"] == "en")
    j.lista_arenas.curselection = lambda: (0,)
    j._carregar_arenas()
    exige("aba de arenas carrega quadro e arenas", j.quadro is not None and len(j.arenas) == 2)
    ev = types.SimpleNamespace(x=j.arenas[0]["x"] * j.fator, y=j.arenas[0]["y"] * j.fator + 100 * j.fator)
    j._clique(ev)
    x0 = j.arenas[0]["x"]
    j._arrastar(types.SimpleNamespace(x=ev.x + 10 * j.fator, y=ev.y))
    exige("arrastar pelo meio move a arena e o disco junto",
          j.arena_sel == 0 and abs(j.arenas[0]["x"] - x0 - 10) < 1e-6)
    j._nova_arena()
    j._alternar_disco()
    exige("nova arena com disco", len(j.arenas) == 3 and j.arenas[2]["disco"] is not None)
    j._remover_arena()
    j._carregar_arenas()
    j.var_cmd["comando"].set("tudo")
    j.var_cmd["video"].set(video)
    j._cmd_mudou()
    j._cmd_video()
    j.var_op["de"].set("20")
    j._cmd_previa()
    exige("aba de comandos monta a linha de comando com config do projeto",
          " tudo " in j.var_previa.get() and "--de 20" in j.var_previa.get()
          and "_config.yaml" in j.var_previa.get(), j.var_previa.get())
    j.var_rodada_conf.set("rodada_1")
    j.var_film_conf.set("video_teste")
    linhas = []
    j.tab_parecer.insert = lambda *a, **k: linhas.append(k.get("values"))
    j._ver_parecer()
    exige("aba de conferencia mostra o parecer", len(linhas) >= 5)
    j.var_rodada_res.set("rodada_1")
    j.var_film_res.set("video_teste")
    j._ver_arquivos()
    exige("aba de resultados lista os arquivos", len(j.arquivos) >= 4)
    j.var_sem_clf.set(True)
    j.var_rodada.set("rodada_2")
    exige("menu lateral com os nove passos e os comandos",
          list(j.telas) == list(A.PASSOS) and len(A.PASSOS) == 10
          and A.PASSOS[:9] == ("projeto", "videos", "arenas", "treinar", "testar", "ler",
                               "conferir", "medicoes", "exportar"))
    j._mostrar("medicoes")
    exige("o menu troca a tela e guarda a escolha", j.tela_atual == "medicoes")
    j._idioma("pt")
    exige("a troca de idioma mantem a tela aberta", j.tela_atual == "medicoes")
    j._idioma("en")
    cab, lin = N.medicoes_da_rodada(j.proj, "rodada_1")
    exige("medicoes juntam as arenas da rodada com sessao e grupo na frente",
          cab[:4] == ["rodada", "sessao", "grupo", "filmagem"] and "arena" in cab
          and len(lin) >= 2 and all(r[3] == "video_teste" for r in lin), str(cab[:8]))
    cam_x, n_x = N.exportar_rodada(j.proj, "rodada_1")
    import openpyxl
    wb = openpyxl.load_workbook(cam_x)
    exige("exportacao grava um Excel de uma aba, uma linha por arena",
          wb.sheetnames == ["medicoes"] and wb["medicoes"].max_row == n_x + 1 == len(lin) + 1
          and [c.value for c in wb["medicoes"][1]] == cab)
    wb.close()
    exige("rodada sem leitura nao exporta nada",
          N.exportar_rodada(j.proj, "rodada_que_nao_existe") == (None, 0))
    j.var_rodada_med.set("rodada_1")
    vistas = []
    j.tab_med.insert = lambda *a, **k: vistas.append(k.get("values"))
    j._ver_medicoes()
    exige("tela de medicoes mostra as linhas da rodada", len(vistas) == len(lin))
    os.remove(cam_x)
    j.tab_leitura.selection = lambda: ()
    j.tab_teste.selection = lambda: ("0",)
    j._ler(teste=True)
    j.exe.esperar(600)
    j.fila.put(("x", None))
    while not j.fila.empty():
        tipo, dado = j.fila.get()
        if tipo == "acabou":
            exige("botao de teste le 10 min numa rodada separada",
                  dado == 0 and "rodada_2_teste" in N.rodadas(j.proj))


def parte_layout_completo(arq, video):
    """Interface 0.5.0: papel do video, copia de arenas, pendencias, grupos de
    medidas, limites do disco, nao localizados e treino ligado a janela."""
    import nucleo as N
    import agrimip_track as A
    import openpyxl
    proj = N.abrir_projeto(arq)
    base = os.path.dirname(arq)
    linhas = N.ler_mapa(proj)
    exige("tabela antiga e lida sem papel", all(l["papel"] == "" for l in linhas))
    N.gravar_mapa(proj["mapa"], linhas)
    exige("tabela sem papel grava as mesmas colunas de antes",
          "papel" not in open(proj["mapa"], encoding="utf-8").readline())

    # medicoes: derivadas e grupos
    cab, lin = N.medicoes_da_rodada(proj, "rodada_1")
    i = {c: k for k, c in enumerate(cab)}
    exige("medicoes trazem as seis colunas calculadas pela janela",
          all(c in i for c in N.DERIVADAS), str([c for c in N.DERIVADAS if c not in i]))
    exige("nao localizados vem logo depois da taxa de deteccao e o limite do disco depois do disco",
          i["nao_localizados_por_quadro"] == i["taxa_deteccao_pct"] + 1
          and i["disco_limite_inferior"] == i["pct_insetos_em_disco"] + 1)
    certo = True
    for r in lin:
        decl, det = r[i["insetos_declarados"]], r[i["insetos_detectados_por_quadro"]]
        disco, nl = r[i["insetos_em_disco_media"]], r[i["nao_localizados_por_quadro"]]
        inf, sup = r[i["disco_limite_inferior"]], r[i["disco_limite_superior"]]
        certo &= abs(nl - max(0.0, decl - det)) < 1e-3 and abs(inf - disco) < 1e-9
        certo &= inf <= sup <= decl and abs(sup - max(disco, min(decl, disco + decl - det))) < 1e-3
        certo &= abs(r[i["nao_localizados_pct"]] - 100.0 * nl / decl) < 0.06
        certo &= abs(r[i["nao_localizados_por_quadro"]] - r[i["insetos_nao_vistos_por_quadro"]]) < 1e-3
    exige("limites do disco e nao localizados conferem com as colunas do motor, arena por arena",
          certo and len(lin) >= 2)
    d = N.colunas_derivadas({"insetos_declarados": 5, "insetos_detectados_por_quadro": 6.2,
                             "insetos_em_disco_media": 1.0})
    exige("deteccao acima do declarado nao gera limite abaixo do inferior nem numero negativo",
          d["nao_localizados_por_quadro"] == 0 and d["disco_limite_superior"] == 1.0)
    exige("arena sem numero declarado nao ganha coluna calculada",
          N.colunas_derivadas({"insetos_detectados_por_quadro": 2.0}) == {})
    grupos_todos = [g for g, _c in N.GRUPOS_MEDIDAS]
    exige("os quatro grupos de medidas", grupos_todos == ["deslocamento", "parada",
                                                         "disco_parede", "qualidade"])
    sem_grupo = [c for c in cab[4:] if N.grupo_da_coluna(c) is None]
    exige("toda medida do motor esta num grupo (so a identificacao fica de fora)",
          set(sem_grupo) <= {"video", "arena", "janela"}, str(sem_grupo))
    cab_q, lin_q = N.medicoes_da_rodada(proj, "rodada_1", ["qualidade"])
    exige("escolher um grupo tira as medidas dos outros e mantem a identificacao",
          cab_q[:4] == cab[:4] and "arena" in cab_q and "taxa_deteccao_pct" in cab_q
          and "velocidade_media_mm_s" not in cab_q and "disco_limite_superior" not in cab_q
          and len(lin_q) == len(lin) and all(len(r) == len(cab_q) for r in lin_q))
    cab_0, _l = N.medicoes_da_rodada(proj, "rodada_1", [])
    exige("sem grupo marcado sobra so a identificacao", set(cab_0[4:]) <= {"video", "arena", "janela"})
    cam_x, n_x = N.exportar_rodada(proj, "rodada_1", grupos=["disco_parede"])
    wb = openpyxl.load_workbook(cam_x)
    cab_x = [c.value for c in wb["medicoes"][1]]
    wb.close()
    os.remove(cam_x)
    exige("exportacao respeita os grupos e continua com uma aba",
          "disco_limite_inferior_pct" in cab_x and "taxa_deteccao_pct" not in cab_x and n_x == len(lin))
    nl = N.nao_localizados_da_filmagem(proj, "rodada_1", "video_teste")
    tot = [r for r in lin if str(r[i["janela"]]) == "total"]
    media = sum(r[i["nao_localizados_por_quadro"]] for r in tot) / len(tot)
    exige("nao localizados da filmagem e a media das arenas na leitura inteira",
          nl is not None and abs(nl[0] - media) < 1e-6 and 0 <= nl[1] <= 100)
    exige("filmagem sem leitura nao tem nao localizados",
          N.nao_localizados_da_filmagem(proj, "rodada_1", "nao_existe") is None)

    # papel do video
    video_b = os.path.join(os.path.dirname(video), "video_b.mp4")
    video_c = os.path.join(os.path.dirname(video), "video_c.mp4")
    shutil.copyfile(video, video_b)
    shutil.copyfile(video, video_c)
    linhas = N.ler_mapa(proj)
    linhas.append(N.linha_de_video(video_b, sessao=1, grupo="A"))
    linhas.append(N.linha_de_video(video_c, sessao="", grupo="A"))
    linhas[0]["papel"], linhas[1]["papel"], linhas[2]["papel"] = "treino", "TESTE ", "qualquer"
    N.gravar_mapa(proj["mapa"], linhas)
    linhas = N.ler_mapa(proj)
    exige("papel gravado e relido; papel desconhecido vira sem papel",
          [l["papel"] for l in linhas] == ["treino", "teste", ""]
          and open(proj["mapa"], encoding="utf-8").readline().strip().endswith(";papel"))
    exige("o motor le a tabela com a coluna papel",
          len(N._projeto_mod().ler_mapa(proj["mapa"], proj)) == 3)
    exige("cada tela ve as filmagens do seu papel e as sem papel",
          [l["nome"] for l in N.linhas_do_papel(linhas, "leitura")] == ["video_c"]
          and [l["nome"] for l in N.linhas_do_papel(linhas, "teste")] == ["video_b", "video_c"]
          and [l["nome"] for l in N.filmagens_de_treino(linhas)] == ["video_teste"])

    # copiar arenas para a sessao
    copiadas, puladas = N.copiar_arenas(proj, "video_teste", linhas)
    a0 = N.arenas_do_config(N.ler_config(N.caminho_config(proj, "video_teste")))
    ab = N.arenas_do_config(N.ler_config(N.caminho_config(proj, "video_b")))
    exige("arenas copiadas so para a filmagem da mesma sessao",
          copiadas == ["video_b"] and puladas == []
          and not os.path.exists(N.caminho_config(proj, "video_c"))
          and [(a["x"], a["y"], a["raio"], a["disco"]["raio"]) for a in ab]
          == [(a["x"], a["y"], a["raio"], a["disco"]["raio"]) for a in a0])
    exige("a filmagem que recebeu as arenas fica pronta como a de origem",
          N.situacao(proj, linhas[1])["faltas"] == N.situacao(proj, linhas[0])["faltas"])
    try:
        N.copiar_arenas(proj, "video_c", linhas)
        barrou = False
    except N.Erro as exc:
        barrou = exc.chave in ("falta_config", "erro_copia_sem_sessao")
    exige("copia de filmagem sem arenas ou sem sessao e barrada", barrou)
    pend = [k for k, _p, _d in N.pendencias(proj, linhas)]
    exige("o que falta para ler aponta arenas e modelo pendentes",
          "pend_arenas" in pend and "pend_modelo" in pend, str(pend))

    # treino pela janela
    conj = "conjunto_teste"
    sit = N.situacao_treino(proj, linhas, conj)
    exige("treino: so o sorteio liberado no comeco, e so com a filmagem de treino",
          sit["filmagens"] == ["video_teste"] and sit["falta"] is None
          and sit["pode"] == {"quadros": True, "marcar": False, "extrair": False,
                              "treinar": False, "congelar": False}, str(sit["pode"]))
    for passo in ("marcar", "extrair", "treinar", "congelar"):
        try:
            N.tarefa_treino(passo, proj, linhas, conj, nome="x-1")
            travou = False
        except N.Erro as exc:
            travou = exc.chave == "erro_tr_ordem"
        exige("treino: passo %s travado antes do anterior" % passo, travou)
    cru = N.ler_config(N.caminho_config(proj, "video_teste"))
    cru.pop("escala_automatica", None)
    cru.pop("diametro_placa_mm", None)
    N.gravar_config(N.caminho_config(proj, "video_teste"), cru)
    t = N.tarefa_treino("quadros", proj, linhas, conj, instantes="2")
    pronto = N.ler_config(N.caminho_config(proj, "video_teste"))
    exige("treino: o sorteio prepara o config da filmagem com a escala do projeto",
          pronto.get("escala_automatica") is True and pronto.get("diametro_placa_mm") == 60.0)
    arq_tr = os.path.join(base, N.ARQ_PROJETO_TREINO)
    mapa_tr = open(os.path.join(base, N.ARQ_MAPA_TREINO), encoding="utf-8").read()
    exige("treino: com papel, o treino recebe um projeto so com as filmagens de treino",
          t[1][0] == N.TREINO and t[1][1:3] == ["quadros", arq_tr] and "--instantes" in t[1]
          and "video_teste" in mapa_tr and "video_b" not in mapa_tr and "video_c" not in mapa_tr
          and json.load(open(arq_tr, encoding="utf-8"))["mapa"] == N.ARQ_MAPA_TREINO)
    exige("treino: o projeto.json nao muda",
          json.load(open(arq, encoding="utf-8"))["mapa"] == "filmagens.csv")
    falhas, texto, _a = rodar(N, [t, ])
    exige("treino: sorteio de quadros roda pela fila da janela", falhas == 0, texto[-600:])
    falhas, texto, _a = rodar(N, [N.tarefa_treino("marcar", proj, linhas, conj)])
    sit = N.situacao_treino(proj, linhas, conj)
    quadros = open(os.path.join(sit["pasta"], "quadros.csv"), encoding="utf-8-sig").read()
    exige("treino: pagina de marcacao montada, e o sorteio so tem a filmagem de treino",
          falhas == 0 and os.path.exists(sit["pagina"]) and "video_teste" in quadros
          and "video_b" not in quadros, texto[-400:])
    exige("treino: extrair espera a marcacao",
          sit["feito"]["quadros"] and not sit["pode"]["extrair"])
    fora = os.path.join(base, "baixado.csv")
    with open(fora, "w", encoding="utf-8") as fh:
        fh.write("codigo;lado;x;y;feito\n")
    N.trazer_marcacao(proj, conj, fora)
    sit = N.situacao_treino(proj, linhas, conj)
    exige("treino: marcacao trazida libera o passo de extrair",
          sit["feito"]["marcar"] and sit["pode"]["extrair"] and not sit["pode"]["treinar"])
    fila = N.tarefas_treino_em_seguida(proj, linhas, conj, nome="teste-arena-clf-1", rascunho=True)
    exige("treino: fila dos passos 3, 4 e 5 montada na ordem, com nome e rascunho",
          [a[1][1] for a in fila] == ["extrair", "treinar", "congelar"]
          and "teste-arena-clf-1" in fila[2][1] and "--rascunho" in fila[2][1])
    try:
        N.tarefas_treino_em_seguida(proj, linhas, conj, nome="")
        ok = False
    except N.Erro as exc:
        ok = exc.chave == "erro_tr_nome"
    exige("treino: fila em seguida pede o nome da versao", ok)
    av = []
    ex = N.Executor(lambda tipo, dado: av.append((tipo, dado)))
    ex.rodar([("falha", N.montar_comando("info", video + "_nao_existe"), None),
              ("nao roda", N.montar_comando("info", video), None)], parar_na_falha=True)
    ex.esperar(120)
    exige("fila com parada na falha nao roda a tarefa seguinte",
          [d for t_, d in av if t_ == "inicio"] == ["falha"])
    try:
        N.tarefa_treino("congelar", dict(proj), linhas, conj, nome="")
        ok = False
    except N.Erro:
        ok = True
    exige("treino: congelar sem treino feito e barrado", ok)
    sem_treino = [dict(l, papel="teste") for l in linhas]
    exige("treino: sem filmagem de treino, a tela diz o motivo",
          N.situacao_treino(proj, sem_treino, conj)["falta"] == "tr_sem_filmagens")
    sem_papel = [dict(l, papel="") for l in linhas]
    exige("treino: sem papel em nenhuma filmagem, o treino recebe o proprio projeto",
          N.projeto_de_treino(proj, sem_papel) == proj["arquivo"]
          and len(N.filmagens_de_treino(sem_papel)) == 3)

    # a janela com tudo isso
    j = A.Janela()
    j._abrir(arq)
    vistos = {"film": [], "ler": [], "teste": []}
    j.tab_film.insert = lambda *a, **k: vistos["film"].append(k.get("values"))
    j.tab_leitura.insert = lambda *a, **k: vistos["ler"].append(k.get("values"))
    j.tab_teste.insert = lambda *a, **k: vistos["teste"].append(k.get("values"))
    pend_vistas = []
    j.lista_pend.insert = lambda *a, **k: pend_vistas.append(a[-1])
    j._atualizar()
    exige("janela: Videos mostra o papel; Ler e Testar so listam as do papel",
          len(vistos["film"]) == 3 and len(vistos["film"][0]) == 7
          and [v[0] for v in vistos["ler"]] == ["video_c"]
          and [v[0] for v in vistos["teste"]] == ["video_b", "video_c"], str(vistos))
    exige("janela: Projeto lista o que falta, com o passo de cada pendencia",
          len(pend_vistas) == len(j.pendencias) >= 2 and all("[" in p for p in pend_vistas))
    j.lista_pend.curselection = lambda: (0,)
    j._ir_pendencia()
    exige("janela: dois cliques na pendencia abrem o passo", j.tela_atual == j.pendencias[0][1])
    j._papel_nas_selecionadas([2], "leitura")
    exige("janela: definir papel grava na tabela", N.ler_mapa(j.proj)[2]["papel"] == "leitura")
    exige("janela: treino mostra os passos liberados do conjunto",
          j.sit_treino is not None and j.sit_treino["pode"]["quadros"])
    j.var_tr["conjunto"].set(conj)
    j._ver_treino()
    exige("janela: troca de conjunto rele a situacao do treino", j.sit_treino["feito"]["quadros"])
    erros = []
    j._erro = lambda exc: erros.append(getattr(exc, "chave", str(exc)))
    j._treino_passo("treinar")
    exige("janela: passo de treino fora de ordem avisa e nao roda",
          erros == ["erro_tr_ordem"] and not j.exe.ocupado())
    j.var_grupo_med["deslocamento"].set(False)
    j._grupos_mudaram()
    exige("janela: grupos de medidas marcados ficam guardados e valem para a tabela",
          j.pref["grupos_medidas"] == ["parada", "disco_parede", "qualidade"]
          and json.load(open(N.ARQ_PREFERENCIAS, encoding="utf-8"))["grupos_medidas"]
          == ["parada", "disco_parede", "qualidade"])
    j.var_rodada_med.set("rodada_1")
    j._ver_medicoes()
    exige("janela: tabela de medicoes sem o grupo desmarcado",
          "velocidade_media_mm_s" not in j.medicoes[0] and "taxa_deteccao_pct" in j.medicoes[0])
    par = []
    j.tab_parecer.insert = lambda *a, **k: par.append(k.get("values"))
    j.var_rodada_conf.set("rodada_1")
    j.var_film_conf.set("video_teste")
    j._ver_parecer()
    exige("janela: Conferir traz os nao localizados como numero proprio",
          par and par[-1][0] == j.T("parecer_nao_localizados") and "%" in par[-1][1])
    j.lista_arenas.curselection = lambda: (0,)
    j._carregar_arenas()
    os.remove(N.caminho_config(j.proj, "video_b"))
    A.messagebox.askyesno = lambda *a, **k: True
    j._copiar_arenas()
    exige("janela: botao Copiar para a sessao grava as arenas na outra filmagem",
          os.path.exists(N.caminho_config(j.proj, "video_b")))
    j._idioma("pt")
    exige("janela: remonta em portugues com as telas novas", j.T.idioma == "pt"
          and list(j.telas) == list(A.PASSOS))


def parte_interface_060(arq, video):
    """Interface 0.6.0: ponto de partida por tamanho de placa, cortes do
    classificador no projeto, parecer completado, arenas em dois passos,
    medidas por hora, serie completa, rodada padrao, Parar e tela Ler limpa."""
    import time
    import nucleo as N
    import agrimip_track as A
    proj = N.abrir_projeto(arq)
    p150 = dict(proj, diametro_placa_mm=150.0, ponto_de_partida="")
    p60 = dict(proj, diametro_placa_mm=60.0, ponto_de_partida="automatico")
    exige("0.6.0: ponto de partida automatico pelo diametro da placa",
          N.ponto_de_partida(p150)[0] == "placa_150mm" and N.ponto_de_partida(p60)[0] == "arena_60mm"
          and os.path.basename(N.config_base(p150)) == "config_de_partida_placa150.yaml")
    exige("0.6.0: ponto de partida escolhido vale sobre o diametro",
          N.ponto_de_partida(dict(p150, ponto_de_partida="arena_60mm"))[0] == "arena_60mm")
    c150 = N.ler_config(N.CONFIG_DE_PARTIDA_PLACA150)
    exige("0.6.0: config da placa de 150 mm tem os valores da leitura da tese e nada do ensaio",
          c150["limiar_piso"] == 8.0 and c150["memoria_quadros"] == 10 and c150["intervalo_s"] == 1.0
          and c150["classificador_corte"] == 0.5 and c150.get("arenas") is None
          and c150.get("mm_por_pixel") is None and c150.get("classificador_npz") is None
          and c150.get("n_esperado") is None and c150["parecer_pareamento_min_pct"] == 40.0)

    linha = N.ler_mapa(proj)[0]
    cfg0 = {k: v for k, v in N.ler_config(N.caminho_config(proj, linha["nome"])).items()
            if not str(k).startswith("parecer_")}
    cfg, _f = N.aplicar_projeto(cfg0, dict(proj, classificador_corte=0.35,
                                           classificador_corte_disco=0.15), linha=linha)
    exige("0.6.0: cortes do classificador declarados no projeto vao para o config",
          cfg["classificador_corte"] == 0.35 and cfg["classificador_corte_disco"] == 0.15)
    partida = N.ler_config(N.ponto_de_partida(proj)[1])
    exige("0.6.0: cortes do parecer que faltam vem do ponto de partida",
          cfg["parecer_pareamento_min_pct"] == partida["parecer_pareamento_min_pct"]
          and cfg["auditoria"].get("parecer_completado_de"))
    exige("0.6.0: config da filmagem guarda o caminho do video para a ficha dos parados",
          cfg["auditoria"]["filmagem"] == linha["caminho"])
    salvo = N.salvar_projeto(arq, {"ponto_de_partida": "arena_60mm", "classificador_corte": "0,45",
                                   "classificador_corte_disco": ""})
    exige("0.6.0: projeto salva ponto de partida e cortes",
          salvo["ponto_de_partida"] == "arena_60mm" and salvo["classificador_corte"] == 0.45
          and salvo["classificador_corte_disco"] is None)
    N.salvar_projeto(arq, {"ponto_de_partida": "automatico", "classificador_corte": ""})
    proj = N.abrir_projeto(arq)

    # arenas em dois passos
    cam = N.caminho_config(proj, linha["nome"])
    antes = N.ler_config(cam)
    tarefas = N.tarefas_arena(proj, linha)
    tmp = os.path.join(proj["configs"], "_arena_%s_motor.yaml" % linha["nome"])
    exige("0.6.0: arena em dois passos, motor sem classificador e ajuste pela razao",
          len(tarefas) == 2 and tarefas[1][1][0].endswith("arenas_pela_razao.py")
          and N.ler_config(tmp)["usar_classificador"] is False)
    falhas, texto, _a = rodar(N, tarefas)
    depois = N.ler_config(cam)
    exige("0.6.0: arenas detectadas e ajustadas sem falha", falhas == 0 and "[arenas]" in texto,
          texto[-800:])
    exige("0.6.0: config da filmagem volta a ser o de antes, com as arenas novas",
          len(depois["arenas"]) == len(antes["arenas"]) and "_alertas_validacao" not in depois
          and depois.get("usar_classificador") == antes.get("usar_classificador")
          and depois["auditoria"]["arenas_ajuste"]["programa"].startswith("arenas_pela_razao")
          and not os.path.exists(tmp), str(depois.get("auditoria")))
    exige("0.6.0: deteccao de arenas sem aviso do modelo no registro",
          "nao achei o modelo" not in texto and "sem mm_por_pixel" not in texto, texto[-800:])

    # medidas por janela de tempo (janela curta para caber no video sintetico)
    cfg = N.ler_config(cam)
    cfg.update(janela_min=0.1, janelar_acima_de_min=0.05)
    N.gravar_config(cam, cfg)
    falhas, texto, _a = rodar(N, [N.tarefa_janelas(proj, linha, "rodada_1")])
    pasta_f = N.pasta_da_filmagem(proj, "rodada_1", linha["nome"])
    exige("0.6.0: medidas por janela gravadas depois da leitura",
          falhas == 0 and os.path.exists(os.path.join(pasta_f, linha["nome"] + "_por_placa_janelas.xlsx")),
          texto[-800:])
    cab, lin = N.medicoes_da_rodada(proj, "rodada_1")
    jan = {str(r[cab.index("janela")]) for r in lin}
    exige("0.6.0: Medicoes trazem a linha total e as janelas", "total" in jan and len(jan) > 1, str(jan))
    falhas, texto, _a = rodar(N, [N.tarefa_conferencia("serie", proj, "rodada_1", linha["nome"])])
    exige("0.6.0: serie temporal completa gravada em CSV",
          falhas == 0 and os.path.exists(os.path.join(pasta_f, linha["nome"] + "_serie_temporal.csv.gz")),
          texto[-800:])
    falhas, texto, _a = rodar(N, [N.tarefa_janelas(proj, linha, "rodada_sem_leitura")])
    exige("0.6.0: janelas sem leitura nao contam como falha", falhas == 0 and "Nada a fazer" in texto)
    exige("0.6.0: Medicoes abrem na rodada que nao e teste",
          N.rodada_padrao(proj, ["rodada_1", "rodada_1_teste"]) == "rodada_1")

    # Parar
    avisos = []
    exe = N.Executor(lambda tp, d: avisos.append((tp, d)))
    exe.rodar([("espera", ["-c", "import time; time.sleep(60)"], None),
               ("depois", ["-c", "print(1)"], None)])
    time.sleep(2)
    exe.parar()
    exe.esperar(60)
    fins = [d for tp, d in avisos if tp == "fim"]
    exige("0.6.0: Parar registra interrompido, nao falha, e nao roda a tarefa seguinte",
          exe.interrompido and fins == [("espera", None)]
          and [d for tp, d in avisos if tp == "acabou"] == [0], str(avisos))

    # janela: tela Ler limpa, ponto de partida, teste depois da cena inicial, janelas na leitura
    j = A.Janela()
    j._abrir(arq)
    j.var_leitura["de"].set("65")
    j.var_rodada.set("outra")
    j._abrir(arq)
    exige("0.6.0: abrir projeto limpa as opcoes da tela Ler",
          j.var_leitura["de"].get() == "" and j.var_rodada.get() == "rodada_1")
    exige("0.6.0: formulario mostra o ponto de partida",
          j.var_proj["ponto_de_partida"].get() == "automatico")
    capt = []
    j._rodar = lambda tarefas, **k: capt.append(list(tarefas))
    j.var_sem_clf.set(True)
    j.tab_teste.selection = lambda: ("0",)
    j._ler(teste=True)
    j.tab_leitura.selection = lambda: ("0",)
    j._ler(so_selecao=True)
    flag = [f for k, f, _t in N.OPCOES if k == "de"][0]
    args_t = capt[0][0][1] if capt else []
    cena = float(j.proj.get("cena_inicial_min") or 0)
    exige("0.6.0: teste de 10 min comeca depois da cena inicial",
          flag in args_t and float(args_t[args_t.index(flag) + 1]) == cena, str(args_t))
    exige("0.6.0: leitura ganha a tarefa das medidas por hora e o teste nao",
          len(capt) == 2 and len(capt[0]) == 1 and [x[0].split(":")[0] for x in capt[1]] == ["tudo", "janelas"],
          str([[x[0] for x in c] for c in capt]))


def main():
    manter = len(sys.argv) > 1
    base = os.path.abspath(sys.argv[1]) if manter else tempfile.mkdtemp(prefix="agrimip_interface_")
    os.makedirs(base, exist_ok=True)
    try:
        arq, video = parte_nucleo(base)
        parte_textos()
        parte_janela(arq, video)
        parte_layout_completo(arq, video)
        parte_interface_060(arq, video)
    finally:
        if not manter:
            shutil.rmtree(base, ignore_errors=True)
    print("\n%d verificacoes, todas passaram." % len(FEITOS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

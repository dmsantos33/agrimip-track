# -*- coding: utf-8 -*-
"""
agrimip_track.py  -  janela do AGRIMIP Track.

    python agrimip_track.py

Menu lateral com nove passos, na ordem do trabalho: Projeto, Videos, Arenas,
Treinar, Testar, Ler, Conferir, Medicoes e Exportar; e Comandos (todos os
comandos do motor, com todas as opcoes). A janela nao tem algoritmo de
leitura: tudo que ela faz esta em nucleo.py, e toda acao mostra a linha de
comando equivalente.
"""
import os
import queue
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nucleo as N                                             # noqa: E402

CAMPOS_PROJETO = [
    ("titulo", "texto"), ("diametro_placa_mm", "numero"), ("diametro_disco_mm", "numero"),
    ("escala_por", "escolha"), ("n_esperado", "numero"), ("n_arenas", "numero"),
    ("cena_inicial_min", "numero"), ("trecho_de_min", "numero"),
    ("trecho_ate_min", "numero"), ("ordem_grupos", "texto"),
    ("ponto_de_partida", "escolha"), ("classificador_corte", "numero"),
    ("classificador_corte_disco", "numero"),
]
ESCOLHAS = {"escala_por": ["disco", "placa"],
            "ponto_de_partida": ["automatico", "arena_60mm", "placa_150mm"]}
OPCOES_LEITURA = ["de", "ate", "a_cada", "ler", "cena_inicio", "processos"]
COR_PLACA, COR_DISCO, COR_SEL = "#ffd400", "#00e0ff", "#ff3b30"


PASSOS = ("projeto", "videos", "arenas", "treinar", "testar", "ler", "conferir", "medicoes",
          "exportar", "comandos")


class Janela(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.pref = N.ler_preferencias()
        self.T = N.Textos(self.pref.get("idioma", "pt"))
        self.proj = None
        self.linhas = []
        self.fila = queue.Queue()
        self.exe = N.Executor(lambda tipo, dado: self.fila.put((tipo, dado)))
        self.ao_acabar = None
        self.ultimo_comando = ""
        self.arenas, self.arena_sel, self.arrasto = [], None, None
        self.quadro, self.foto, self.fator, self.video_arena = None, None, 1.0, None
        # cabe na tela: sem isso, em tela pequena ou com ampliacao do Windows o
        # rodape (registro e botao Parar) ficava abaixo da borda
        lar = min(1280, max(980, int(self.winfo_screenwidth()) - 40))
        alt = min(780, max(640, int(self.winfo_screenheight()) - 90))
        self.geometry("%dx%d" % (lar, alt))
        self.minsize(980, 640)
        self.protocol("WM_DELETE_WINDOW", self._sair)
        self._montar()
        ultimo = self.pref.get("projeto")
        if ultimo and os.path.exists(ultimo):
            self._abrir(ultimo)
        self.after(120, self._bombear)

    # ------------------------------------------------------------ estrutura
    def _montar(self):
        T = self.T
        for w in self.winfo_children():
            w.destroy()
        self.title(T("titulo_janela", versao=N.VERSAO, programa=N.versao_motor()))
        barra = tk.Menu(self)
        m = tk.Menu(barra, tearoff=0)
        m.add_command(label=T("menu_novo"), command=self._novo)
        m.add_command(label=T("menu_abrir"), command=self._escolher_projeto)
        m.add_separator()
        m.add_command(label=T("menu_sair"), command=self._sair)
        barra.add_cascade(label=T("menu_arquivo"), menu=m)
        m = tk.Menu(barra, tearoff=0)
        for cod in self.T.idiomas():
            m.add_command(label=self.T.tudo["_idiomas"][cod],
                          command=lambda c=cod: self._idioma(c))
        barra.add_cascade(label=T("menu_idioma"), menu=m)
        m = tk.Menu(barra, tearoff=0)
        m.add_command(label=T("menu_manual"), command=self._manual)
        m.add_command(label=T("menu_sobre"),
                      command=lambda: messagebox.showinfo(T("menu_sobre"),
                                                          T("sobre", versao=N.VERSAO)))
        barra.add_cascade(label=T("menu_ajuda"), menu=m)
        self.config(menu=barra)

        self.rot_projeto = ttk.Label(self, text=T("sem_projeto"), padding=(8, 6))
        self.rot_projeto.pack(fill="x")
        painel = ttk.Panedwindow(self, orient="vertical")
        painel.pack(fill="both", expand=True)
        corpo = ttk.Frame(painel)
        painel.add(corpo, weight=4)
        # menu lateral: os nove passos na ordem do trabalho, e os comandos avulsos
        menu = ttk.Frame(corpo, padding=(8, 8))
        menu.pack(side="left", fill="y")
        self.area = ttk.Frame(corpo)
        self.area.pack(side="left", fill="both", expand=True)
        self.telas, self.bts_menu = {}, {}
        montadores = {"projeto": self._tela_projeto, "videos": self._tela_videos,
                      "arenas": self._aba_arenas, "treinar": self._aba_treino,
                      "testar": self._tela_testar, "ler": self._aba_leitura,
                      "conferir": self._aba_conferencia, "medicoes": self._tela_medicoes,
                      "exportar": self._tela_exportar, "comandos": self._aba_comandos}
        for i, chave in enumerate(PASSOS):
            if chave == "comandos":
                ttk.Label(menu, text="").pack()
            rotulo = T("passo_" + chave)
            if chave != "comandos":
                rotulo = "%d. %s" % (i + 1, rotulo)
            bt = ttk.Button(menu, text=rotulo, width=16,
                            command=lambda c=chave: self._mostrar(c))
            bt.pack(fill="x", pady=2)
            self.bts_menu[chave] = bt
            quadro = ttk.Frame(self.area, padding=8)
            cab = ttk.Frame(quadro)
            cab.pack(fill="x", pady=(0, 6))
            ttk.Label(cab, text=rotulo, font=("TkDefaultFont", 12, "bold")).pack(anchor="w")
            ttk.Label(cab, text=T("tela_" + chave), foreground="#555", wraplength=760,
                      justify="left").pack(anchor="w")
            miolo = ttk.Frame(quadro)
            miolo.pack(fill="both", expand=True)
            montadores[chave](miolo)
            self.telas[chave] = quadro
        self._mostrar(getattr(self, "tela_atual", None) or PASSOS[0], atualizar=False)

        baixo = ttk.Frame(painel, padding=(8, 2))
        painel.add(baixo, weight=1)
        linha = ttk.Frame(baixo)
        linha.pack(fill="x")
        self.rot_estado = ttk.Label(linha, text=T("estado_parado"))
        self.rot_estado.pack(side="left")
        ttk.Button(linha, text=T("bt_parar"), command=self._parar).pack(side="right")
        ttk.Button(linha, text=T("bt_copiar_comando"),
                   command=self._copiar_comando).pack(side="right", padx=6)
        self.log = tk.Text(baixo, height=8, wrap="none", state="disabled")
        self.log.pack(fill="both", expand=True)
        self._atualizar()

    def _mostrar(self, chave, atualizar=True):
        """Troca a tela mostrada a direita do menu."""
        if chave not in self.telas:
            chave = PASSOS[0]
        for c, quadro in self.telas.items():
            quadro.pack_forget()
            self.bts_menu[c].state(["!pressed"])
        self.telas[chave].pack(fill="both", expand=True)
        self.bts_menu[chave].state(["pressed"])
        self.tela_atual = chave
        if atualizar:
            self._atualizar()

    def _idioma(self, cod):
        self.pref["idioma"] = cod
        N.gravar_preferencias(self.pref)
        self.T = N.Textos(cod)
        self._montar()
        if self.proj is not None:
            self._abrir(self.proj["arquivo"])

    def _manual(self):
        cam = os.path.normpath(os.path.join(N.AQUI, "..", "MANUAL.md"))
        if os.path.exists(cam):
            N.abrir_no_sistema(cam)

    def _sair(self):
        if self.exe.ocupado() and not messagebox.askyesno(self.T("menu_sair"),
                                                          self.T("pergunta_sair_rodando")):
            return
        self.exe.parar()
        self.destroy()

    def _erro(self, exc):
        messagebox.showerror(self.T("erro"), self.T.erro(exc))

    def _precisa_projeto(self):
        if self.proj is None:
            messagebox.showinfo(self.T("aviso"), self.T("abra_um_projeto"))
            return False
        return True

    # ------------------------------------------------------------ execucao
    def _rodar(self, tarefas, ao_acabar=None, parar_na_falha=False):
        if not tarefas:
            return
        try:
            self.exe.rodar(tarefas, parar_na_falha=parar_na_falha)
        except N.Erro as exc:
            self._erro(exc)
            return
        self.ao_acabar = ao_acabar
        self.rot_estado.config(text=self.T("estado_rodando", n=len(tarefas)))

    def _parar(self):
        if self.exe.ocupado():
            self.exe.parar()
            self._escrever(self.T("log_parado"))

    def _copiar_comando(self):
        if self.ultimo_comando:
            self.clipboard_clear()
            self.clipboard_append(self.ultimo_comando)

    def _escrever(self, texto):
        self.log.config(state="normal")
        self.log.insert("end", texto + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _bombear(self):
        try:
            while True:
                tipo, dado = self.fila.get_nowait()
                if tipo == "inicio":
                    self._escrever("")
                    self._escrever("== " + dado)
                    self.rot_estado.config(text=self.T("estado_tarefa", titulo=dado))
                elif tipo == "comando":
                    self.ultimo_comando = dado
                    self._escrever("> " + dado)
                elif tipo == "linha":
                    self._escrever(dado)
                elif tipo == "fim":
                    titulo, codigo = dado
                    if codigo is None:
                        self._escrever(self.T("log_interrompido", titulo=titulo))
                    else:
                        self._escrever(self.T("log_ok" if codigo == 0 else "log_falhou",
                                              titulo=titulo, codigo=codigo))
                elif tipo == "acabou":
                    chave = ("estado_interrompido" if getattr(self.exe, "interrompido", False)
                             else "estado_fim" if dado == 0 else "estado_fim_falhas")
                    self.rot_estado.config(text=self.T(chave, n=dado))
                    feito, self.ao_acabar = self.ao_acabar, None
                    if feito:
                        feito()
                    self._atualizar()
        except queue.Empty:
            pass
        self.after(120, self._bombear)

    # ------------------------------------------------------------ projeto
    def _novo(self):
        pasta = filedialog.askdirectory(title=self.T("dlg_pasta_projeto"))
        if not pasta:
            return
        nome = simpledialog.askstring(self.T("menu_novo"), self.T("dlg_nome_projeto"),
                                      initialvalue=os.path.basename(pasta))
        if not nome:
            return
        try:
            self._abrir(N.criar_projeto(pasta, {"nome": nome, "titulo": nome}))
        except Exception as exc:                                # noqa
            self._erro(exc)

    def _escolher_projeto(self):
        cam = filedialog.askopenfilename(title=self.T("menu_abrir"),
                                         filetypes=[("projeto.json", "projeto.json")])
        if cam:
            self._abrir(cam)

    def _abrir(self, caminho):
        try:
            self.proj = N.abrir_projeto(caminho)
            self.linhas = N.ler_mapa(self.proj)
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self.pref["projeto"] = self.proj["arquivo"]
        N.gravar_preferencias(self.pref)
        self.rot_projeto.config(text=self.T("projeto_aberto", nome=self.proj["nome"],
                                            pasta=os.path.dirname(self.proj["arquivo"])))
        for chave, _tipo in CAMPOS_PROJETO:
            v = self.proj.get(chave)
            if isinstance(v, list):
                v = ", ".join(v)
            if chave == "ponto_de_partida" and not v:
                v = "automatico"
            self.var_proj[chave].set("" if v is None else v)
        self.var_proj["modelo"].set(self.proj.get("modelo") or "")
        # as opcoes da tela Ler sao de uma rodada de um projeto: nao passam para outro
        for var in self.var_leitura.values():
            var.set("")
        self.var_rodada.set("rodada_1")
        self.var_sem_clf.set(False)
        self._escrever(self.T("log_partida", arquivo=os.path.basename(N.config_base(self.proj))))
        self._atualizar_lista_modelos()
        self._atualizar()

    def _tela_projeto(self, f):
        T = self.T
        cima = ttk.LabelFrame(f, text=T("grupo_ensaio"), padding=8)
        cima.pack(fill="x")
        self.var_proj = {}
        for i, (chave, tipo) in enumerate(CAMPOS_PROJETO):
            lin, col = divmod(i, 2)
            ttk.Label(cima, text=T("campo_" + chave)).grid(row=lin, column=col * 2,
                                                           sticky="w", padx=4, pady=2)
            var = tk.StringVar()
            self.var_proj[chave] = var
            if tipo == "escolha":
                w = ttk.Combobox(cima, textvariable=var,
                                 values=ESCOLHAS.get(chave, ["disco", "placa"]),
                                 state="readonly", width=12)
            else:
                w = ttk.Entry(cima, textvariable=var, width=38 if tipo == "texto" else 12)
            w.grid(row=lin, column=col * 2 + 1, sticky="w", padx=4, pady=2)
        lin = (len(CAMPOS_PROJETO) + 1) // 2
        ttk.Label(cima, text=T("campo_modelo")).grid(row=lin, column=0, sticky="w", padx=4)
        self.var_proj["modelo"] = tk.StringVar()
        ttk.Entry(cima, textvariable=self.var_proj["modelo"], width=58).grid(
            row=lin, column=1, columnspan=2, sticky="we", padx=4)
        ttk.Button(cima, text=T("bt_procurar"), command=self._escolher_modelo).grid(
            row=lin, column=3, sticky="w")
        ttk.Label(cima, text=T("campo_modelo_lista")).grid(row=lin + 1, column=0,
                                                         sticky="w", padx=4, pady=2)
        self.var_lista_modelos = tk.StringVar()
        self.modelos_achados = []
        self.cb_modelos = ttk.Combobox(cima, textvariable=self.var_lista_modelos,
                                       state="readonly", width=56)
        self.cb_modelos.grid(row=lin + 1, column=1, columnspan=2, sticky="we", padx=4, pady=2)
        self.cb_modelos.bind("<<ComboboxSelected>>", self._modelo_da_lista)
        ttk.Button(cima, text=T("bt_atualizar_lista"),
                   command=self._atualizar_lista_modelos).grid(row=lin + 1, column=3, sticky="w")
        ttk.Button(cima, text=T("bt_salvar_projeto"), command=self._salvar_projeto).grid(
            row=lin + 2, column=0, sticky="w", padx=4, pady=6)
        ttk.Label(cima, text=T("dica_modelo"), foreground="#555", wraplength=600,
                  justify="left").grid(row=lin + 2, column=1, columnspan=3, sticky="w")
        baixo = ttk.LabelFrame(f, text=T("grupo_pendencias"), padding=8)
        baixo.pack(fill="both", expand=True, pady=(8, 0))
        self.lista_pend = tk.Listbox(baixo, height=5, exportselection=False)
        self.lista_pend.pack(fill="both", expand=True)
        self.lista_pend.bind("<Double-Button-1>", lambda e: self._ir_pendencia())
        self.pendencias = []
        self._atualizar_lista_modelos()

    def _ver_pendencias(self):
        self.lista_pend.delete(0, "end")
        self.pendencias = []
        if self.proj is None:
            return
        try:
            self.pendencias = N.pendencias(self.proj, self.linhas)
        except Exception as exc:                                # noqa
            self._escrever(str(exc))
        if not self.pendencias:
            self.lista_pend.insert("end", self.T("pend_nada"))
        for chave, passo, dados in self.pendencias:
            if "campo" in dados:
                dados = dict(dados, campo=self.T("campo_" + dados["campo"]))
            self.lista_pend.insert("end", "%s  [%s]" % (self.T(chave, **dados),
                                                         self.T("passo_" + passo)))

    def _ir_pendencia(self):
        sel = self.lista_pend.curselection()
        if sel and sel[0] < len(self.pendencias):
            self._mostrar(self.pendencias[sel[0]][1])

    def _tela_videos(self, f):
        T = self.T
        meio = ttk.LabelFrame(f, text=T("grupo_filmagens"), padding=8)
        meio.pack(fill="both", expand=True, pady=(8, 0))
        # os botoes entram antes da tabela: no pack, quem entra primeiro garante
        # o seu espaco, e a tabela fica com o que sobra (antes os botoes saiam
        # cortados quando a tabela pedia mais largura que a janela tinha)
        bts = ttk.Frame(meio)
        bts.pack(side="right", fill="y", padx=(8, 0))
        colunas = ("usar", "sessao", "grupo", "papel", "nome", "modelo", "situacao")
        self.tab_film = ttk.Treeview(meio, columns=colunas, show="headings", height=9)
        for c, larg in zip(colunas, (45, 55, 100, 70, 190, 130, 220)):
            self.tab_film.heading(c, text=T("col_" + c))
            self.tab_film.column(c, width=larg, minwidth=40, anchor="w")
        self.tab_film.pack(fill="both", expand=True, side="left")
        for chave, cmd in (("bt_adicionar_videos", self._adicionar_videos),
                           ("bt_definir_grupo", lambda: self._definir("grupo")),
                           ("bt_definir_sessao", lambda: self._definir("sessao")),
                           ("bt_definir_papel", self._definir_papel),
                           ("bt_definir_modelo", self._definir_modelo),
                           ("bt_alternar_usar", self._alternar_usar),
                           ("bt_remover", self._remover_videos)):
            ttk.Button(bts, text=T(chave), command=cmd).pack(fill="x", pady=2)

    def _rotulo_modelo(self, m):
        onde, rel, _cam = m
        return "%s   [%s]" % (rel, self.T("onde_" + onde))

    def _atualizar_lista_modelos(self):
        """Relista os modelos das pastas do aplicativo e do projeto aberto."""
        arq = self.proj["arquivo"] if self.proj else None
        self.modelos_achados = N.listar_modelos(arq)
        rotulos = [self._rotulo_modelo(m) for m in self.modelos_achados]
        self.cb_modelos.configure(values=rotulos)
        self.var_lista_modelos.set("")
        atual = os.path.normcase(os.path.abspath(self._caminho_modelo_atual())) \
            if self._caminho_modelo_atual() else None
        for m, r in zip(self.modelos_achados, rotulos):
            if atual and os.path.normcase(os.path.abspath(m[2])) == atual:
                self.var_lista_modelos.set(r)
        return rotulos

    def _caminho_modelo_atual(self):
        m = self.var_proj["modelo"].get() if "modelo" in self.var_proj else ""
        if m and self.proj and not os.path.isabs(m):
            m = os.path.join(os.path.dirname(self.proj["arquivo"]), m)
        return m

    def _modelo_da_lista(self, _ev=None):
        """O modelo escolhido na lista vai para o campo do modelo (salve o projeto)."""
        rot = self.var_lista_modelos.get()
        for m in self.modelos_achados:
            if self._rotulo_modelo(m) == rot:
                self.var_proj["modelo"].set(m[2])
                return m[2]
        return None

    def _escolher_modelo(self):
        cam = filedialog.askopenfilename(title=self.T("campo_modelo"),
                                         filetypes=[("npz", "*.npz"), ("*", "*.*")])
        if cam:
            self.var_proj["modelo"].set(cam)

    def _salvar_projeto(self):
        if not self._precisa_projeto():
            return
        try:
            dados = {k: v.get() for k, v in self.var_proj.items()}
            self.proj = N.salvar_projeto(self.proj["arquivo"], dados)
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self._escrever(self.T("log_projeto_salvo"))
        self._escrever(self.T("log_partida", arquivo=os.path.basename(N.config_base(self.proj))))
        self._atualizar()

    def _gravar_mapa(self):
        try:
            N.gravar_mapa(self.proj["mapa"], self.linhas,
                          self.proj.get("coluna_sessao") or "sessao",
                          self.proj.get("coluna_grupo") or "grupo")
        except Exception as exc:                                # noqa
            self._erro(exc)
            self.linhas = N.ler_mapa(self.proj)
        self._atualizar()

    def _selecionadas(self):
        return [int(i) for i in self.tab_film.selection()]

    def _adicionar_videos(self):
        if not self._precisa_projeto():
            return
        tipos = " ".join("*" + e for e in N.EXT_VIDEO)
        cams = filedialog.askopenfilenames(title=self.T("bt_adicionar_videos"),
                                           filetypes=[("video", tipos), ("*", "*.*")])
        tem = {l["nome"] for l in self.linhas}
        for cam in cams:
            l = N.linha_de_video(cam)
            if l["nome"] not in tem:
                self.linhas.append(l)
                tem.add(l["nome"])
        self._gravar_mapa()

    def _definir(self, campo):
        sel = self._selecionadas()
        if not sel:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_filmagem"))
            return
        v = simpledialog.askstring(self.T("col_" + campo), self.T("dlg_" + campo))
        if v is None:
            return
        for i in sel:
            self.linhas[i][campo] = v.strip()
        self._gravar_mapa()

    def _texto_papel(self, papel):
        return self.T("papel_" + (papel or "nenhum"))

    def _definir_papel(self):
        """Papel das filmagens selecionadas: treino, teste, leitura ou sem papel."""
        sel = self._selecionadas()
        if not sel:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_filmagem"))
            return
        rotulos = {self._texto_papel(p): p for p in N.PAPEIS}
        dlg = tk.Toplevel(self)
        dlg.title(self.T("col_papel"))
        dlg.transient(self)
        ttk.Label(dlg, text=self.T("dlg_papel", n=len(sel)), wraplength=520,
                  justify="left").pack(anchor="w", padx=10, pady=(10, 4))
        var = tk.StringVar(value=self._texto_papel(""))
        ttk.Combobox(dlg, textvariable=var, values=list(rotulos), state="readonly",
                     width=30).pack(anchor="w", padx=10, pady=4)

        def confirmar():
            papel = rotulos.get(var.get(), "")
            dlg.destroy()
            self._papel_nas_selecionadas(sel, papel)

        bts = ttk.Frame(dlg)
        bts.pack(fill="x", padx=10, pady=(4, 10))
        ttk.Button(bts, text=self.T("bt_cancelar"), command=dlg.destroy).pack(side="right")
        ttk.Button(bts, text=self.T("bt_ok"), command=confirmar).pack(side="right", padx=4)
        dlg.update_idletasks()
        dlg.geometry("+%d+%d" % (int(self.winfo_rootx() or 0) + 120,
                                 int(self.winfo_rooty() or 0) + 160))
        dlg.grab_set()
        self.wait_window(dlg)

    def _papel_nas_selecionadas(self, sel, papel):
        for i in sel:
            if i < len(self.linhas):
                self.linhas[i]["papel"] = N.papel_valido(papel)
        self._gravar_mapa()

    def _definir_modelo(self):
        """Modelo proprio das filmagens selecionadas, ou volta ao do projeto."""
        sel = self._selecionadas()
        if not sel:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_filmagem"))
            return
        achados = N.listar_modelos(self.proj["arquivo"])
        do_projeto = self.T("modelo_do_projeto")
        opcoes = [do_projeto] + [self._rotulo_modelo(m) for m in achados]
        dlg = tk.Toplevel(self)
        dlg.title(self.T("col_modelo"))
        dlg.transient(self)
        ttk.Label(dlg, text=self.T("dlg_modelo", n=len(sel)), wraplength=560,
                  justify="left").pack(anchor="w", padx=10, pady=(10, 4))
        var = tk.StringVar(value=do_projeto)
        ttk.Combobox(dlg, textvariable=var, values=opcoes, state="readonly",
                     width=72).pack(fill="x", padx=10, pady=4)
        avulso = {"cam": ""}

        def procurar():
            cam = filedialog.askopenfilename(parent=dlg, title=self.T("campo_modelo"),
                                             filetypes=[("modelo", "*.npz"), ("*", "*.*")])
            if cam:
                avulso["cam"] = cam
                var.set(cam)

        def confirmar():
            v = var.get()
            if v == do_projeto:
                cam = ""
            elif avulso["cam"] and v == avulso["cam"]:
                cam = v
            else:
                cam = next((m[2] for m in achados if self._rotulo_modelo(m) == v), "")
            dlg.destroy()
            self._modelo_nas_selecionadas(sel, cam)

        bts = ttk.Frame(dlg)
        bts.pack(fill="x", padx=10, pady=(4, 10))
        ttk.Button(bts, text=self.T("bt_procurar"), command=procurar).pack(side="left")
        ttk.Button(bts, text=self.T("bt_cancelar"), command=dlg.destroy).pack(side="right")
        ttk.Button(bts, text=self.T("bt_ok"), command=confirmar).pack(side="right", padx=4)
        # abre sobre a janela principal, e nao no canto da tela
        dlg.update_idletasks()
        dlg.geometry("+%d+%d" % (int(self.winfo_rootx() or 0) + 120,
                                 int(self.winfo_rooty() or 0) + 160))
        dlg.grab_set()
        self.wait_window(dlg)

    def _modelo_nas_selecionadas(self, sel, cam):
        """Grava o modelo nas linhas; caminho vazio volta ao modelo do projeto."""
        base = os.path.dirname(self.proj["arquivo"])
        valor = N.caminho_no_projeto(base, cam) if cam else ""
        for i in sel:
            if i < len(self.linhas):
                self.linhas[i]["modelo"] = valor
        self._gravar_mapa()

    def _texto_modelo(self, linha):
        cam, origem = N.modelo_da_filmagem(self.proj, linha)
        if origem == "projeto":
            return self.T("modelo_do_projeto")
        return os.path.basename(cam)

    def _alternar_usar(self):
        for i in self._selecionadas():
            self.linhas[i]["usar"] = not self.linhas[i]["usar"]
        self._gravar_mapa()

    def _remover_videos(self):
        sel = set(self._selecionadas())
        if sel and messagebox.askyesno(self.T("bt_remover"), self.T("pergunta_remover")):
            self.linhas = [l for i, l in enumerate(self.linhas) if i not in sel]
            self._gravar_mapa()

    def _texto_situacao(self, linha):
        s = N.situacao(self.proj, linha)
        if not s["faltas"]:
            return self.T("situacao_pronta", n=s["arenas"])
        return "; ".join(self.T(k) for k in s["faltas"])

    # ------------------------------------------------------------ atualizar
    def _atualizar(self):
        """Recarrega as listas das abas a partir do projeto em disco."""
        nomes = [l["nome"] for l in self.linhas]
        self.tab_film.delete(*self.tab_film.get_children())
        self.tab_leitura.delete(*self.tab_leitura.get_children())
        self.tab_teste.delete(*self.tab_teste.get_children())
        if self.proj is not None:
            for i, l in enumerate(self.linhas):
                sit = self._texto_situacao(l)
                papel = l.get("papel") or ""
                self.tab_film.insert("", "end", iid=str(i), values=(
                    self.T("sim") if l["usar"] else self.T("nao"), l["sessao"], l["grupo"],
                    self._texto_papel(papel), l["nome"], self._texto_modelo(l), sit))
                # o papel decide em que tela o video aparece; sem papel, em todas
                if l["usar"] and papel in ("", "leitura"):
                    self.tab_leitura.insert("", "end", iid=str(i),
                                            values=(l["nome"], l["grupo"], sit))
                if l["usar"] and papel in ("", "teste"):
                    self.tab_teste.insert("", "end", iid=str(i),
                                          values=(l["nome"], l["grupo"], sit))
        for lista in (self.lista_arenas,):
            atual = lista.curselection()
            lista.delete(0, "end")
            for n in nomes:
                lista.insert("end", n)
            if atual and atual[0] < len(nomes):
                lista.selection_set(atual[0])
        rods = N.rodadas(self.proj) if self.proj is not None else []
        for combo, var in ((self.cb_rodada_conf, self.var_rodada_conf),
                           (self.cb_rodada_res, self.var_rodada_res),
                           (self.cb_rodada_med, self.var_rodada_med)):
            combo.config(values=rods)
            if var.get() not in rods:
                if combo is self.cb_rodada_med:
                    var.set(N.rodada_padrao(self.proj, rods) if rods else "")
                else:
                    var.set(rods[-1] if rods else "")
        for combo, var in ((self.cb_film_conf, self.var_film_conf),
                           (self.cb_film_res, self.var_film_res)):
            combo.config(values=nomes)
            if var.get() not in nomes:              # ja abre na primeira filmagem
                var.set(nomes[0] if nomes else "")
        self.cb_cmd_video.config(values=[l["caminho"] for l in self.linhas])
        self._ver_parecer()
        self._ver_arquivos()
        self._ver_pendencias()
        self._ver_treino()
        if getattr(self, "tela_atual", "") == "medicoes":
            self._ver_medicoes()

    # ------------------------------------------------------------ arenas
    def _aba_arenas(self, f):
        T = self.T
        esq = ttk.Frame(f)
        esq.pack(side="left", fill="y")
        ttk.Label(esq, text=T("grupo_filmagens")).pack(anchor="w")
        self.lista_arenas = tk.Listbox(esq, width=34, height=8, exportselection=False)
        self.lista_arenas.pack(fill="y", expand=True)
        self.lista_arenas.bind("<<ListboxSelect>>", lambda e: self._carregar_arenas())
        for chave, cmd in (("bt_detectar", lambda: self._detectar(False)),
                           ("bt_detectar_todas", lambda: self._detectar(True)),
                           ("bt_nova_arena", self._nova_arena),
                           ("bt_remover_arena", self._remover_arena),
                           ("bt_disco", self._alternar_disco),
                           ("bt_salvar_arenas", self._salvar_arenas),
                           ("bt_copiar_sessao", self._copiar_arenas)):
            ttk.Button(esq, text=T(chave), command=cmd).pack(fill="x", pady=2)
        self.rot_arenas = ttk.Label(esq, text="", wraplength=230, foreground="#555")
        self.rot_arenas.pack(anchor="w", pady=6)
        ttk.Label(esq, text=T("dica_arenas"), wraplength=230, foreground="#555").pack(anchor="w")
        self.tela = tk.Canvas(f, background="#222", highlightthickness=0)
        self.tela.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.tela.bind("<Button-1>", self._clique)
        self.tela.bind("<B1-Motion>", self._arrastar)
        self.tela.bind("<ButtonRelease-1>", lambda e: setattr(self, "arrasto", None))
        self.tela.bind("<Configure>", lambda e: self._desenhar(refazer=True))

    def _linha_arena(self):
        sel = self.lista_arenas.curselection()
        return self.linhas[sel[0]] if sel and sel[0] < len(self.linhas) else None

    def _carregar_arenas(self):
        linha = self._linha_arena()
        self.arenas, self.arena_sel, self.quadro = [], None, None
        if linha is None or self.proj is None:
            return
        cam = N.caminho_config(self.proj, linha["nome"])
        if os.path.exists(cam):
            self.arenas = N.arenas_do_config(N.ler_config(cam))
        self.video_arena = linha["caminho"]
        if os.path.exists(linha["caminho"]):
            self.quadro = N.quadro_do_video(linha["caminho"])
        self._desenhar(refazer=True)

    def _detectar(self, todas):
        if not self._precisa_projeto():
            return
        linhas = [l for l in self.linhas if l["usar"]] if todas else [self._linha_arena()]
        linhas = [l for l in linhas if l is not None and os.path.exists(l["caminho"])]
        if not linhas:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_filmagem"))
            return
        try:
            tarefas = [t for l in linhas for t in N.tarefas_arena(self.proj, l)]
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self._rodar(tarefas, ao_acabar=self._carregar_arenas)

    def _nova_arena(self):
        if self.quadro is None:
            return
        alt, larg = self.quadro.shape[:2]
        raio = (sum(a["raio"] for a in self.arenas) / len(self.arenas)) if self.arenas \
            else min(alt, larg) / 5.0
        self.arenas.append({"nome": None, "x": larg / 2.0, "y": alt / 2.0, "raio": raio,
                            "disco": None})
        self.arena_sel = len(self.arenas) - 1
        self._desenhar()

    def _remover_arena(self):
        if self.arena_sel is not None and self.arena_sel < len(self.arenas):
            del self.arenas[self.arena_sel]
            self.arena_sel = None
            self._desenhar()

    def _alternar_disco(self):
        if self.arena_sel is None or self.arena_sel >= len(self.arenas):
            return
        a = self.arenas[self.arena_sel]
        a["disco"] = None if a["disco"] else {"x": a["x"], "y": a["y"], "raio": a["raio"] / 3.0}
        self._desenhar()

    def _salvar_arenas(self):
        linha = self._linha_arena()
        if linha is None or self.proj is None:
            return
        cam = N.caminho_config(self.proj, linha["nome"])
        try:
            base = N.ler_config(cam if os.path.exists(cam) else N.config_base(self.proj))
            N.gravar_config(cam, N.arenas_para_config(base, self.arenas))
            _c, faltas = N.preparar_config(self.proj, linha["nome"])
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self._escrever(self.T("log_arenas_salvas", nome=linha["nome"], n=len(self.arenas)))
        self._carregar_arenas()
        self._atualizar()

    def _copiar_arenas(self):
        """Salva as arenas da filmagem aberta e copia para as outras da sessao."""
        linha = self._linha_arena()
        if linha is None or self.proj is None or not self.arenas:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_filmagem"))
            return
        if not messagebox.askyesno(self.T("bt_copiar_sessao"),
                                   self.T("pergunta_copiar_sessao", nome=linha["nome"],
                                          sessao=linha["sessao"])):
            return
        nome = linha["nome"]
        self._salvar_arenas()
        try:
            copiadas, puladas = N.copiar_arenas(self.proj, nome, self.linhas)
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self._escrever(self.T("log_arenas_copiadas", n=len(copiadas),
                              nomes=", ".join(copiadas) or "-"))
        for n, motivo in puladas:
            self._escrever("  %s: %s" % (n, self.T(motivo)))
        self._atualizar()

    def _ponto(self, evento):
        return evento.x / self.fator, evento.y / self.fator

    def _clique(self, evento):
        x, y = self._ponto(evento)
        i, parte = N.achar_arena(self.arenas, x, y)
        self.arena_sel = i
        self.arrasto = None if i is None else (i, parte, x, y)
        self._desenhar()

    def _arrastar(self, evento):
        if not self.arrasto:
            return
        i, parte, x0, y0 = self.arrasto
        x, y = self._ponto(evento)
        a = self.arenas[i]
        alvo = a["disco"] if parte.startswith("disco") else a
        if parte in ("borda", "disco_borda"):
            alvo["raio"] = max(4.0, ((x - alvo["x"]) ** 2 + (y - alvo["y"]) ** 2) ** 0.5)
        else:
            dx, dy = x - x0, y - y0
            alvo["x"] += dx
            alvo["y"] += dy
            if parte == "placa" and a["disco"]:
                a["disco"]["x"] += dx
                a["disco"]["y"] += dy
        self.arrasto = (i, parte, x, y)
        self._desenhar()

    def _desenhar(self, refazer=False):
        tela = self.tela
        tela.delete("all")
        if self.quadro is None:
            self.rot_arenas.config(text="")
            return
        alt, larg = self.quadro.shape[:2]
        if refazer or self.foto is None:
            from PIL import Image, ImageTk
            lw, lh = max(tela.winfo_width(), 200), max(tela.winfo_height(), 200)
            self.fator = min(lw / float(larg), lh / float(alt))
            img = Image.fromarray(self.quadro[:, :, ::-1]).resize(
                (max(1, int(larg * self.fator)), max(1, int(alt * self.fator))))
            self.foto = ImageTk.PhotoImage(img)
        tela.create_image(0, 0, image=self.foto, anchor="nw")
        k = self.fator
        for i, a in enumerate(self.arenas):
            cor = COR_SEL if i == self.arena_sel else COR_PLACA
            tela.create_oval((a["x"] - a["raio"]) * k, (a["y"] - a["raio"]) * k,
                             (a["x"] + a["raio"]) * k, (a["y"] + a["raio"]) * k,
                             outline=cor, width=2)
            tela.create_text(a["x"] * k, (a["y"] - a["raio"]) * k + 12, text=str(i + 1),
                             fill=cor)
            d = a["disco"]
            if d:
                tela.create_oval((d["x"] - d["raio"]) * k, (d["y"] - d["raio"]) * k,
                                 (d["x"] + d["raio"]) * k, (d["y"] + d["raio"]) * k,
                                 outline=COR_DISCO, width=2, dash=(4, 3))
        com_disco = sum(1 for a in self.arenas if a["disco"])
        self.rot_arenas.config(text=self.T("resumo_arenas", n=len(self.arenas), d=com_disco))

    # ------------------------------------------------------------ leitura
    def _tela_testar(self, f):
        T = self.T
        bts = ttk.Frame(f)
        bts.pack(side="right", fill="y", padx=(8, 0))
        colunas = ("nome", "grupo", "situacao")
        self.tab_teste = ttk.Treeview(f, columns=colunas, show="headings", height=8)
        for c, larg in zip(colunas, (240, 120, 360)):
            self.tab_teste.heading(c, text=T("col_" + c))
            self.tab_teste.column(c, width=larg, minwidth=40, anchor="w")
        self.tab_teste.pack(fill="both", expand=True, side="left")
        ttk.Button(bts, text=T("bt_teste_10min"),
                   command=lambda: self._ler(teste=True)).pack(fill="x", pady=2)
        ttk.Button(bts, text=T("bt_ir_conferir"),
                   command=lambda: self._mostrar("conferir")).pack(fill="x", pady=2)

    def _aba_leitura(self, f):
        T = self.T
        cima = ttk.LabelFrame(f, text=T("grupo_leitura"), padding=8)
        cima.pack(fill="x")
        ttk.Label(cima, text=T("campo_rodada")).grid(row=0, column=0, sticky="w", padx=4)
        self.var_rodada = tk.StringVar(value="rodada_1")
        ttk.Entry(cima, textvariable=self.var_rodada, width=24).grid(row=0, column=1, sticky="w")
        self.var_leitura = {}
        for i, chave in enumerate(OPCOES_LEITURA):
            lin, col = divmod(i, 3)
            ttk.Label(cima, text=T("op_" + chave)).grid(row=lin + 1, column=col * 2,
                                                        sticky="w", padx=4, pady=2)
            var = tk.StringVar()
            self.var_leitura[chave] = var
            ttk.Entry(cima, textvariable=var, width=10).grid(row=lin + 1, column=col * 2 + 1,
                                                             sticky="w", padx=4)
        self.var_amostra_no = tk.StringVar(value="meio")
        ttk.Label(cima, text=T("op_amostra_no")).grid(row=3, column=0, sticky="w", padx=4)
        ttk.Combobox(cima, textvariable=self.var_amostra_no, values=["meio", "inicio"],
                     state="readonly", width=8).grid(row=3, column=1, sticky="w", padx=4)
        self.var_sem_mapas = tk.BooleanVar(value=False)
        self.var_mapas_janela = tk.BooleanVar(value=False)
        self.var_sem_clf = tk.BooleanVar(value=False)
        ttk.Checkbutton(cima, text=T("op_sem_mapas"), variable=self.var_sem_mapas).grid(
            row=3, column=2, columnspan=2, sticky="w")
        ttk.Checkbutton(cima, text=T("op_mapas_por_janela"),
                        variable=self.var_mapas_janela).grid(row=3, column=4, columnspan=2,
                                                             sticky="w")
        ttk.Checkbutton(cima, text=T("op_sem_classificador"), variable=self.var_sem_clf).grid(
            row=4, column=0, columnspan=6, sticky="w", padx=4, pady=(4, 0))
        ttk.Label(cima, text=T("dica_leitura"), foreground="#555", wraplength=800,
                  justify="left").grid(row=5, column=0, columnspan=6, sticky="w", padx=4, pady=4)

        meio = ttk.Frame(f)
        meio.pack(fill="both", expand=True, pady=(8, 0))
        bts = ttk.Frame(meio)
        bts.pack(side="right", fill="y", padx=(8, 0))
        colunas = ("nome", "grupo", "situacao")
        self.tab_leitura = ttk.Treeview(meio, columns=colunas, show="headings", height=8)
        for c, larg in zip(colunas, (240, 120, 360)):
            self.tab_leitura.heading(c, text=T("col_" + c))
            self.tab_leitura.column(c, width=larg, minwidth=40, anchor="w")
        self.tab_leitura.pack(fill="both", expand=True, side="left")
        ttk.Button(bts, text=T("bt_ler_selecionadas"),
                   command=lambda: self._ler(so_selecao=True)).pack(fill="x", pady=2)
        ttk.Button(bts, text=T("bt_ler_todas"), command=self._ler).pack(fill="x", pady=2)

    def _ler(self, so_selecao=False, teste=False):
        if not self._precisa_projeto():
            return
        tabela = self.tab_teste if teste else self.tab_leitura
        sel = [int(i) for i in tabela.selection()]
        if (so_selecao or teste) and not sel:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_filmagem"))
            return
        linhas = [self.linhas[i] for i in sel] if (so_selecao or teste) \
            else N.linhas_do_papel(self.linhas, "leitura")
        if teste:
            linhas = linhas[:1]
        rodada = (self.var_rodada.get().strip() or "rodada_1") + ("_teste" if teste else "")
        op = {k: v.get() for k, v in self.var_leitura.items()}
        op.update(amostra_no=self.var_amostra_no.get() if op.get("a_cada") else "",
                  sem_mapas=self.var_sem_mapas.get(),
                  mapas_por_janela=self.var_mapas_janela.get())
        if teste:
            # o teste comeca depois dos minutos da cena inicial, que o motor usa
            # como referencia do que esta parado
            de = N._num(op.get("de"))
            if de is None:
                de = max(N._num(self.proj.get("trecho_de_min")) or 0.0,
                         N._num(self.proj.get("cena_inicial_min")) or 0.0)
            op.update(de=de, ate=de + 10.0, a_cada="", ler="", amostra_no="")
        else:
            for chave, campo in (("de", "trecho_de_min"), ("ate", "trecho_ate_min")):
                if not op.get(chave) and self.proj.get(campo) is not None:
                    op[chave] = self.proj[campo]
        tarefas, barradas, nomes = [], [], []
        try:
            for l in linhas:
                faltas = N.situacao(self.proj, l)["faltas"]
                if self.var_sem_clf.get():
                    faltas = [k for k in faltas if k != "falta_modelo"]
                if faltas:
                    barradas.append("%s: %s" % (l["nome"], "; ".join(self.T(k) for k in faltas)))
                    continue
                N.preparar_config(self.proj, l["nome"], self.var_sem_clf.get(), linha=l)
                tarefas.append(N.tarefa_leitura(self.proj, l, rodada, "tudo", **op))
                nomes.append(l["nome"])
                if not teste:
                    tarefas.append(N.tarefa_janelas(self.proj, l, rodada))
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        if barradas:
            messagebox.showwarning(self.T("aviso"),
                                   self.T("filmagens_barradas") + "\n\n" + "\n".join(barradas))
        if tarefas:
            N.gravar_rodada(self.proj, rodada, nomes, op)
            self._rodar(tarefas)

    # ------------------------------------------------------------ conferencia
    def _seletor(self, f):
        linha = ttk.Frame(f)
        linha.pack(fill="x")
        v_rod, v_film = tk.StringVar(), tk.StringVar()
        ttk.Label(linha, text=self.T("campo_rodada")).pack(side="left")
        cb_rod = ttk.Combobox(linha, textvariable=v_rod, state="readonly", width=26)
        cb_rod.pack(side="left", padx=6)
        ttk.Label(linha, text=self.T("col_nome")).pack(side="left")
        cb_film = ttk.Combobox(linha, textvariable=v_film, state="readonly", width=44)
        cb_film.pack(side="left", padx=6)
        return linha, cb_rod, v_rod, cb_film, v_film

    def _aba_conferencia(self, f):
        T = self.T
        linha, self.cb_rodada_conf, self.var_rodada_conf, self.cb_film_conf, \
            self.var_film_conf = self._seletor(f)
        self.cb_rodada_conf.bind("<<ComboboxSelected>>", lambda e: self._ver_parecer())
        self.cb_film_conf.bind("<<ComboboxSelected>>", lambda e: self._ver_parecer())
        colunas = ("item", "valor", "criterio", "veredito")
        self.tab_parecer = ttk.Treeview(f, columns=colunas, show="headings", height=8)
        for c, larg in zip(colunas, (420, 120, 160, 120)):
            self.tab_parecer.heading(c, text=T("col_" + c))
            self.tab_parecer.column(c, width=larg, anchor="w")
        self.tab_parecer.pack(fill="both", expand=True, pady=8)
        ttk.Label(f, text=T("dica_parecer"), foreground="#555", wraplength=820,
                  justify="left").pack(anchor="w")
        bts = ttk.Frame(f)
        bts.pack(fill="x", pady=6)
        for chave, qual in (("bt_teto", "teto"), ("bt_quadros", "quadros"),
                            ("bt_folha", "folha"), ("bt_parados", "parados"),
                            ("bt_serie", "serie")):
            ttk.Button(bts, text=T(chave),
                       command=lambda q=qual: self._conferencia(q)).pack(side="left", padx=2)
        ttk.Button(bts, text=T("bt_video_conferencia"),
                   command=self._video_conferencia).pack(side="left", padx=2)
        ttk.Button(bts, text=T("bt_abrir_pasta"),
                   command=lambda: self._abrir_pasta(self.var_rodada_conf,
                                                     self.var_film_conf)).pack(side="right")

    def _ver_parecer(self):
        self.tab_parecer.delete(*self.tab_parecer.get_children())
        rod, film = self.var_rodada_conf.get(), self.var_film_conf.get()
        if self.proj is None or not rod or not film:
            return
        try:
            for r in N.ler_parecer(self.proj, rod, film):
                self.tab_parecer.insert("", "end", values=(r["item"], r["valor"],
                                                           r["criterio"], r["veredito"]))
            nl = N.nao_localizados_da_filmagem(self.proj, rod, film)
            if nl is not None:
                self.tab_parecer.insert("", "end", values=(
                    self.T("parecer_nao_localizados"), "%.2f (%.1f%%)" % nl, "", ""))
        except Exception as exc:                                # noqa
            self._escrever(str(exc))

    def _conferencia(self, qual):
        rod, film = self.var_rodada_conf.get(), self.var_film_conf.get()
        if self.proj is None or not rod or (qual in ("parados", "serie") and not film):
            messagebox.showinfo(self.T("aviso"), self.T("selecione_rodada"))
            return
        try:
            self._rodar([N.tarefa_conferencia(qual, self.proj, rod, film or None)])
        except Exception as exc:                                # noqa
            self._erro(exc)

    def _video_conferencia(self):
        rod, film = self.var_rodada_conf.get(), self.var_film_conf.get()
        linha = next((l for l in self.linhas if l["nome"] == film), None)
        if self.proj is None or not rod or linha is None:
            messagebox.showinfo(self.T("aviso"), self.T("selecione_rodada"))
            return
        self._rodar([N.tarefa_leitura(self.proj, linha, rod, "conferir", segundos=60)])

    def _abrir_pasta(self, v_rod, v_film):
        if self.proj is None or not v_rod.get():
            return
        pasta = N.pasta_da_rodada(self.proj, v_rod.get())
        if v_film.get() and os.path.isdir(os.path.join(pasta, v_film.get())):
            pasta = os.path.join(pasta, v_film.get())
        if os.path.isdir(pasta):
            N.abrir_no_sistema(pasta)

    # ------------------------------------------------------------ resultados
    def _tela_medicoes(self, f):
        T = self.T
        linha = ttk.Frame(f)
        linha.pack(fill="x")
        ttk.Label(linha, text=T("campo_rodada")).pack(side="left")
        self.var_rodada_med = tk.StringVar()
        self.cb_rodada_med = ttk.Combobox(linha, textvariable=self.var_rodada_med,
                                          state="readonly", width=26)
        self.cb_rodada_med.pack(side="left", padx=6)
        self.cb_rodada_med.bind("<<ComboboxSelected>>", lambda e: self._ver_medicoes())
        self.rot_medicoes = ttk.Label(linha, text="")
        self.rot_medicoes.pack(side="left", padx=10)
        ttk.Button(linha, text=T("bt_exportar_rodada"),
                   command=self._exportar_rodada).pack(side="right")
        marcas = ttk.Frame(f)
        marcas.pack(fill="x", pady=(6, 0))
        ttk.Label(marcas, text=T("campo_grupos_medidas")).pack(side="left")
        guardados = self.pref.get("grupos_medidas")
        self.var_grupo_med = {}
        for grupo, _colunas in N.GRUPOS_MEDIDAS:
            var = tk.BooleanVar(value=(guardados is None or grupo in guardados))
            self.var_grupo_med[grupo] = var
            ttk.Checkbutton(marcas, text=T("grupo_med_" + grupo), variable=var,
                            command=self._grupos_mudaram).pack(side="left", padx=6)
        ttk.Label(f, text=T("dica_medicoes"), foreground="#555", wraplength=820,
                  justify="left").pack(anchor="w", pady=(4, 0))
        caixa = ttk.Frame(f)
        caixa.pack(fill="both", expand=True, pady=8)
        self.tab_med = ttk.Treeview(caixa, columns=(), show="headings", height=10)
        rolo = ttk.Scrollbar(caixa, orient="horizontal", command=self.tab_med.xview)
        self.tab_med.configure(xscrollcommand=rolo.set)
        rolo.pack(side="bottom", fill="x")
        rolo_v = ttk.Scrollbar(caixa, orient="vertical", command=self.tab_med.yview)
        self.tab_med.configure(yscrollcommand=rolo_v.set)
        rolo_v.pack(side="right", fill="y")
        self.tab_med.pack(fill="both", expand=True)
        self.medicoes = ([], [])

    def _grupos_escolhidos(self):
        return [g for g, _c in N.GRUPOS_MEDIDAS if self.var_grupo_med[g].get()]

    def _grupos_mudaram(self):
        self.pref["grupos_medidas"] = self._grupos_escolhidos()
        N.gravar_preferencias(self.pref)
        self._ver_medicoes()

    def _ver_medicoes(self):
        self.tab_med.delete(*self.tab_med.get_children())
        self.medicoes = ([], [])
        rod = self.var_rodada_med.get()
        if self.proj is not None and rod:
            try:
                self.medicoes = N.medicoes_da_rodada(self.proj, rod, self._grupos_escolhidos())
            except Exception as exc:                            # noqa
                self._escrever("[medicoes] %s\n" % exc)
        cab, linhas = self.medicoes
        self.tab_med.configure(columns=tuple(cab))
        for c in cab:
            self.tab_med.heading(c, text=c)
            self.tab_med.column(c, width=120, minwidth=60, anchor="w", stretch=False)
        for r in linhas:
            self.tab_med.insert("", "end", values=tuple(
                "" if v is None else ("%.4g" % v if isinstance(v, float) else v) for v in r))
        self.rot_medicoes.config(text=self.T("medicoes_resumo", n=len(linhas),
                                             f=len({r[3] for r in linhas})))

    def _exportar_rodada(self):
        if not self._precisa_projeto():
            return
        rod = self.var_rodada_res.get() if self.tela_atual == "exportar" \
            else self.var_rodada_med.get()
        rod = rod or self.var_rodada_med.get() or self.var_rodada_res.get()
        try:
            cam, n = N.exportar_rodada(self.proj, rod, grupos=self._grupos_escolhidos())
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        if not cam:
            messagebox.showinfo(self.T("aviso"), self.T("sem_medicoes"))
            return
        self._escrever(self.T("log_exportado", n=n, caminho=cam) + "\n")
        self._atualizar()
        messagebox.showinfo(self.T("aviso"), self.T("log_exportado", n=n, caminho=cam))

    def _tela_exportar(self, f):
        T = self.T
        topo = ttk.Frame(f)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Button(topo, text=T("bt_exportar_rodada"),
                   command=self._exportar_rodada).pack(side="left")
        ttk.Label(topo, text=T("dica_exportar"), foreground="#555", wraplength=560,
                  justify="left").pack(side="left", padx=10)
        linha, self.cb_rodada_res, self.var_rodada_res, self.cb_film_res, \
            self.var_film_res = self._seletor(f)
        self.cb_rodada_res.bind("<<ComboboxSelected>>", lambda e: self._ver_arquivos())
        self.cb_film_res.bind("<<ComboboxSelected>>", lambda e: self._ver_arquivos())
        ttk.Button(linha, text=T("bt_abrir_pasta"),
                   command=lambda: self._abrir_pasta(self.var_rodada_res,
                                                     self.var_film_res)).pack(side="right")
        self.lista_arquivos = tk.Listbox(f, exportselection=False)
        self.lista_arquivos.pack(fill="both", expand=True, pady=8)
        self.lista_arquivos.bind("<Double-Button-1>", lambda e: self._abrir_arquivo())
        ttk.Label(f, text=T("dica_resultados"), foreground="#555", wraplength=820,
                  justify="left").pack(anchor="w")
        self.arquivos = []

    def _ver_arquivos(self):
        self.lista_arquivos.delete(0, "end")
        self.arquivos = []
        rod, film = self.var_rodada_res.get(), self.var_film_res.get()
        if self.proj is None or not rod or not film:
            return
        self.arquivos = N.arquivos_da_filmagem(self.proj, rod, film)
        base = N.pasta_da_filmagem(self.proj, rod, film)
        for a in self.arquivos:
            self.lista_arquivos.insert("end", os.path.relpath(a, base))

    def _abrir_arquivo(self):
        sel = self.lista_arquivos.curselection()
        if sel and sel[0] < len(self.arquivos):
            N.abrir_no_sistema(self.arquivos[sel[0]])

    # ------------------------------------------------------------ treino
    def _aba_treino(self, f):
        T = self.T
        topo = ttk.Frame(f)
        topo.pack(fill="x")
        ttk.Label(topo, text=T("campo_conjunto")).pack(side="left")
        self.var_tr = {k: tk.StringVar() for k in ("conjunto", "instantes", "nome", "corte",
                                                    "autor", "especie", "estagio")}
        self.var_tr["conjunto"].set("conjunto_1")
        self.var_tr["instantes"].set("3")
        e = ttk.Entry(topo, textvariable=self.var_tr["conjunto"], width=18)
        e.pack(side="left", padx=6)
        e.bind("<FocusOut>", lambda ev: self._ver_treino())
        ttk.Button(topo, text=T("bt_tr_pasta"), command=self._tr_abrir_pasta).pack(side="right")
        self.rot_tr_film = ttk.Label(f, text="", foreground="#555", wraplength=820,
                                     justify="left")
        self.rot_tr_film.pack(anchor="w", pady=(4, 6))
        self.var_tr_refazer = tk.BooleanVar(value=False)
        self.var_tr_partir = tk.BooleanVar(value=False)
        self.var_tr_rascunho = tk.BooleanVar(value=False)
        passos = ttk.Frame(f)
        passos.pack(fill="x")
        self.bt_tr, self.rot_tr = {}, {}
        for i, passo in enumerate(N.PASSOS_TREINO):
            bt = ttk.Button(passos, text="%d. %s" % (i + 1, T("tr_passo_" + passo)), width=30,
                            command=lambda q=passo: self._treino_passo(q))
            bt.grid(row=i, column=0, sticky="w", pady=2)
            self.bt_tr[passo] = bt
            extra = ttk.Frame(passos)
            extra.grid(row=i, column=1, sticky="w", padx=8)
            if passo == "quadros":
                ttk.Label(extra, text=T("campo_tr_instantes")).pack(side="left")
                ttk.Entry(extra, textvariable=self.var_tr["instantes"], width=5).pack(
                    side="left", padx=4)
                ttk.Checkbutton(extra, text=T("op_tr_refazer"),
                                variable=self.var_tr_refazer).pack(side="left", padx=6)
            elif passo == "marcar":
                self.bt_tr_trazer = ttk.Button(extra, text=T("bt_tr_trazer"),
                                               command=self._tr_trazer_marcacao)
                self.bt_tr_trazer.pack(side="left")
            elif passo == "treinar":
                ttk.Checkbutton(extra, text=T("op_tr_partir"),
                                variable=self.var_tr_partir).pack(side="left")
            elif passo == "congelar":
                for chave, larg in (("nome", 26), ("corte", 5)):
                    ttk.Label(extra, text=T("campo_tr_" + chave)).pack(side="left")
                    ttk.Entry(extra, textvariable=self.var_tr[chave], width=larg).pack(
                        side="left", padx=4)
                ttk.Checkbutton(extra, text=T("op_tr_rascunho"),
                                variable=self.var_tr_rascunho).pack(side="left", padx=6)
            rot = ttk.Label(passos, text="", foreground="#555")
            rot.grid(row=i, column=2, sticky="w", padx=8)
            self.rot_tr[passo] = rot
        ficha = ttk.Frame(f)
        ficha.pack(fill="x", pady=(4, 0))
        for chave, larg in (("autor", 24), ("especie", 24), ("estagio", 12)):
            ttk.Label(ficha, text=T("campo_tr_" + chave)).pack(side="left")
            ttk.Entry(ficha, textvariable=self.var_tr[chave], width=larg).pack(side="left",
                                                                                padx=(4, 10))
        self.bt_tr_seguida = ttk.Button(ficha, text=T("bt_tr_seguida"),
                                        command=self._treino_em_seguida)
        self.bt_tr_seguida.pack(side="right")
        self.rot_tr_resumo = ttk.Label(f, text="", wraplength=820, justify="left")
        self.rot_tr_resumo.pack(anchor="w", pady=(8, 2))
        colunas = ("corte", "recall", "precisao", "recall_disco", "recall_borda",
                   "recall_chao", "dif_recall_grupos")
        self.tab_tr = ttk.Treeview(f, columns=colunas, show="headings", height=4)
        for c in colunas:
            self.tab_tr.heading(c, text=T("col_tr_" + c))
            self.tab_tr.column(c, width=110, minwidth=60, anchor="w")
        self.tab_tr.pack(fill="both", expand=True)
        ttk.Label(f, text=T("dica_treino"), foreground="#555", wraplength=820,
                  justify="left").pack(anchor="w", pady=(4, 0))

    def _tr_conjunto(self):
        return self.var_tr["conjunto"].get().strip() or "conjunto_1"

    def _ver_treino(self):
        """Estado de cada passo do treino: o que ja foi feito e o que esta liberado."""
        self.tab_tr.delete(*self.tab_tr.get_children())
        self.sit_treino = None
        if self.proj is None:
            for passo in N.PASSOS_TREINO:
                self.bt_tr[passo].config(state="disabled")
                self.rot_tr[passo].config(text="")
            self.bt_tr_trazer.config(state="disabled")
            self.bt_tr_seguida.config(state="disabled")
            self.rot_tr_film.config(text="")
            self.rot_tr_resumo.config(text="")
            return
        try:
            sit = N.situacao_treino(self.proj, self.linhas, self._tr_conjunto())
        except Exception as exc:                                # noqa
            self._escrever(str(exc))
            return
        self.sit_treino = sit
        T = self.T
        if sit["falta"]:
            self.rot_tr_film.config(text=T("erro_" + sit["falta"]))
        else:
            self.rot_tr_film.config(text=T("tr_filmagens", n=len(sit["filmagens"]),
                                           nomes=", ".join(sit["filmagens"])))
        for passo in N.PASSOS_TREINO:
            self.bt_tr[passo].config(state="normal" if sit["pode"][passo] else "disabled")
            if passo == "congelar":
                texto = ""
            elif sit["feito"][passo]:
                texto = T("tr_feito")
            elif sit["pode"][passo]:
                texto = T("tr_a_fazer")
            else:
                texto = T("tr_travado")
            self.rot_tr[passo].config(text=texto)
        self.bt_tr_trazer.config(state="normal" if sit["feito"]["quadros"] else "disabled")
        self.bt_tr_seguida.config(state="normal" if sit["pode"]["extrair"] else "disabled")
        res = sit["resumo"]
        if not res:
            self.rot_tr_resumo.config(text="")
            return
        self.rot_tr_resumo.config(text=T(
            "tr_resumo", filmagens=res.get("n_filmagens"), insetos=res.get("n_insetos_marcados"),
            candidatos=res.get("n_candidatos"), corte="%.2f" % float(res.get("corte_sugerido") or 0),
            teto="%.2f" % float(res.get("teto_de_recall") or 0)))
        for v in res.get("validacao_por_corte") or []:
            self.tab_tr.insert("", "end", values=tuple(
                "" if v.get(c) is None else "%.2f" % float(v[c])
                for c in ("corte", "recall", "precisao", "recall_disco", "recall_borda",
                          "recall_chao", "dif_recall_grupos")))

    def _treino_passo(self, passo):
        """Roda um passo do treino. O passo 2 monta a pagina de marcacao e a abre."""
        if not self._precisa_projeto():
            return
        op = {}
        if passo == "quadros":
            op = {"instantes": self.var_tr["instantes"].get(),
                  "refazer": self.var_tr_refazer.get()}
        elif passo == "treinar" and self.var_tr_partir.get():
            op = {"partir_de": N.modelo_da_filmagem(self.proj)[0]}
        elif passo == "congelar":
            op = {k: self.var_tr[k].get() for k in ("nome", "corte", "autor", "especie",
                                                     "estagio")}
            op["rascunho"] = self.var_tr_rascunho.get()
        try:
            tarefa = N.tarefa_treino(passo, self.proj, self.linhas, self._tr_conjunto(), **op)
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        depois = None
        if passo == "marcar":
            depois = self._tr_abrir_pagina
        elif passo == "congelar":
            depois = self._atualizar_lista_modelos
        self._rodar([tarefa], ao_acabar=depois)

    def _treino_em_seguida(self):
        """Passos 3, 4 e 5 numa fila; para na primeira falha."""
        if not self._precisa_projeto():
            return
        op = {k: self.var_tr[k].get() for k in ("nome", "corte", "autor", "especie", "estagio")}
        op["rascunho"] = self.var_tr_rascunho.get()
        if self.var_tr_partir.get():
            op["partir_de"] = N.modelo_da_filmagem(self.proj)[0]
        try:
            tarefas = N.tarefas_treino_em_seguida(self.proj, self.linhas,
                                                  self._tr_conjunto(), **op)
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self._rodar(tarefas, ao_acabar=self._atualizar_lista_modelos, parar_na_falha=True)

    def _tr_abrir_pagina(self):
        sit = N.situacao_treino(self.proj, self.linhas, self._tr_conjunto())
        if os.path.exists(sit["pagina"]):
            self._escrever(self.T("log_tr_pagina", caminho=sit["pagina"], pasta=sit["pasta"]))
            try:
                N.abrir_no_sistema(sit["pagina"])
            except Exception as exc:                            # noqa
                self._escrever(str(exc))

    def _tr_trazer_marcacao(self):
        if not self._precisa_projeto():
            return
        cam = filedialog.askopenfilename(title=self.T("bt_tr_trazer"),
                                         filetypes=[("marcacao.csv", "*.csv"), ("*", "*.*")])
        if not cam:
            return
        try:
            destino = N.trazer_marcacao(self.proj, self._tr_conjunto(), cam)
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self._escrever(self.T("log_tr_marcacao", caminho=destino))
        self._atualizar()

    def _tr_abrir_pasta(self):
        if self.proj is None:
            return
        pasta = N.pasta_do_conjunto(self.proj, self._tr_conjunto())
        if os.path.isdir(pasta):
            N.abrir_no_sistema(pasta)

    # ------------------------------------------------------------ comandos
    def _aba_comandos(self, f):
        T = self.T
        ttk.Label(f, text=T("dica_comandos"), foreground="#555", wraplength=820,
                  justify="left").grid(row=0, column=0, columnspan=4, sticky="w")
        self.var_cmd = {k: tk.StringVar() for k in ("comando", "video", "config", "saida")}
        self.var_cmd["comando"].set("info")
        ttk.Label(f, text=T("cmd_comando")).grid(row=1, column=0, sticky="w", pady=2)
        cb = ttk.Combobox(f, textvariable=self.var_cmd["comando"], values=N.COMANDOS,
                          state="readonly", width=14)
        cb.grid(row=1, column=1, sticky="w")
        cb.bind("<<ComboboxSelected>>", lambda e: self._cmd_mudou())
        self.rot_cmd = ttk.Label(f, text="", foreground="#555")
        self.rot_cmd.grid(row=1, column=2, columnspan=2, sticky="w")
        ttk.Label(f, text=T("cmd_video")).grid(row=2, column=0, sticky="w", pady=2)
        self.cb_cmd_video = ttk.Combobox(f, textvariable=self.var_cmd["video"], width=78)
        self.cb_cmd_video.grid(row=2, column=1, columnspan=2, sticky="we")
        self.cb_cmd_video.bind("<<ComboboxSelected>>", lambda e: self._cmd_video())
        ttk.Button(f, text=T("bt_procurar"),
                   command=lambda: self._cmd_procurar("video")).grid(row=2, column=3)
        ttk.Label(f, text=T("cmd_config")).grid(row=3, column=0, sticky="w", pady=2)
        ttk.Entry(f, textvariable=self.var_cmd["config"], width=80).grid(
            row=3, column=1, columnspan=2, sticky="we")
        ttk.Button(f, text=T("bt_procurar"),
                   command=lambda: self._cmd_procurar("config")).grid(row=3, column=3)
        ttk.Label(f, text=T("cmd_saida")).grid(row=4, column=0, sticky="w", pady=2)
        ttk.Entry(f, textvariable=self.var_cmd["saida"], width=80).grid(
            row=4, column=1, columnspan=2, sticky="we")
        ttk.Button(f, text=T("bt_procurar"),
                   command=lambda: self._cmd_procurar("saida")).grid(row=4, column=3)
        caixa = ttk.LabelFrame(f, text=T("cmd_opcoes"), padding=6)
        caixa.grid(row=5, column=0, columnspan=4, sticky="we", pady=6)
        self.var_op, self.w_op = {}, {}
        for i, (chave, flag, tipo) in enumerate(N.OPCOES):
            lin, col = divmod(i, 3)
            if tipo == "sim":
                var = tk.BooleanVar(value=False)
                w = ttk.Checkbutton(caixa, text="%s  %s" % (flag, T("op_" + chave)), variable=var)
                w.grid(row=lin, column=col * 2, columnspan=2, sticky="w", padx=4, pady=1)
            else:
                var = tk.StringVar()
                ttk.Label(caixa, text="%s  %s" % (flag, T("op_" + chave))).grid(
                    row=lin, column=col * 2, sticky="w", padx=4, pady=1)
                w = ttk.Entry(caixa, textvariable=var, width=12)
                w.grid(row=lin, column=col * 2 + 1, sticky="w", padx=4)
            self.var_op[chave], self.w_op[chave] = var, w
        self.var_previa = tk.StringVar()
        ttk.Entry(f, textvariable=self.var_previa, state="readonly").grid(
            row=6, column=0, columnspan=4, sticky="we")
        ttk.Button(f, text=T("bt_ver_comando"), command=self._cmd_previa).grid(
            row=7, column=0, sticky="w", pady=6)
        ttk.Button(f, text=T("bt_executar"), command=self._cmd_executar).grid(
            row=7, column=1, sticky="w", pady=6)
        f.columnconfigure(2, weight=1)
        self._cmd_mudou()

    def _cmd_mudou(self):
        cmd = self.var_cmd["comando"].get()
        validas = N.OPCOES_POR_COMANDO.get(cmd, [])
        for chave, w in self.w_op.items():
            w.config(state="normal" if chave in validas else "disabled")
        self.rot_cmd.config(text=self.T("ajuda_" + cmd))

    def _cmd_video(self):
        """Ao escolher um video do projeto, preenche config e saida dele."""
        if self.proj is None:
            return
        linha = next((l for l in self.linhas if l["caminho"] == self.var_cmd["video"].get()), None)
        if linha is None:
            return
        cam = N.caminho_config(self.proj, linha["nome"])
        self.var_cmd["config"].set(cam if os.path.exists(cam) else N.config_base(self.proj))
        self.var_cmd["saida"].set(os.path.join(self.proj["saida"], "avulso", linha["nome"]))

    def _cmd_procurar(self, qual):
        if qual == "saida":
            cam = filedialog.askdirectory()
        else:
            cam = filedialog.askopenfilename()
        if cam:
            self.var_cmd[qual].set(cam)

    def _cmd_args(self):
        op = {k: v.get() for k, v in self.var_op.items()}
        return N.montar_comando(self.var_cmd["comando"].get(), self.var_cmd["video"].get().strip(),
                                self.var_cmd["config"].get().strip() or None,
                                self.var_cmd["saida"].get().strip() or None, **op)

    def _cmd_previa(self):
        try:
            self.var_previa.set(N.linha_de_comando(self._cmd_args()))
        except Exception as exc:                                # noqa
            self._erro(exc)

    def _cmd_executar(self):
        try:
            args = self._cmd_args()
        except Exception as exc:                                # noqa
            self._erro(exc)
            return
        self.var_previa.set(N.linha_de_comando(args))
        self._rodar([(self.var_cmd["comando"].get(), args, None)])


def main():
    Janela().mainloop()


if __name__ == "__main__":
    main()

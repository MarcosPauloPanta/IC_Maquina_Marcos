from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from src.controller.arduino import ArduinoController
from src.controller.axis import Axis
from src.controller.machine import Machine
from src.controller.point_sequence import PointSequence
from src.GUI.spatial_map import SpatialMap

CONFIG_FILE = Path("calibration.json")


class MainWindow:
    # Velocidade fixa para toda a sequência automática de análise.
    ANALYSIS_SPEED_STEPS_S = 500

    LIGHT = {"bg": "#F4F4F1", "panel": "#FFFFFF", "field": "#E4E4DF", "text": "#181818", "accent": "#74451F", "border": "#A9A9A2", "danger": "#A51D2D"}
    DARK = {"bg": "#141516", "panel": "#1D1F21", "field": "#25282B", "text": "#F5F5F2", "accent": "#E24A55", "border": "#464A4F", "danger": "#E04450"}

    def __init__(self, root):
        self.root = root
        self.root.title("Máquina de Análise")
        # Inicia maximizada, mas permite redimensionar normalmente.
        # Isso dá espaço para a GUI sem depender de uma resolução específica.
        self.root.geometry("1120x820")
        self.root.minsize(800, 600)
        try:
            self.root.state("zoomed")  # Maximizada no Windows
        except tk.TclError:
            pass
        self.arduino = None
        self.machine = Machine(Axis(200, 16, 8, calibrated_steps_per_mm=201), Axis(200, 16, 8, calibrated_steps_per_mm=199), Axis(200, 16, 8, calibrated_steps_per_mm=200))
        self.sequence = PointSequence()
        self.dark_mode = False
        self.analysis_running = False
        self.spatial_running = False
        self.spatial_stop_event = threading.Event()
        self.spatial_origin_set = False
        self.jog_axis = None
        self.jog_direction = 0
        self.jog_refresh_id = None
        self.last_pos_request = 0
        self.limit_window = None
        self.last_limits_request = 0.0
        self.limit_states = {
            key: None
            for key in ("X_PLUS", "X_MINUS", "Y_PLUS", "Y_MINUS", "Z_PLUS", "Z_MINUS")
        }
        self.limit_status_vars = {
            key: tk.StringVar(value="DESCONHECIDO")
            for key in self.limit_states
        }
        self.limit_status_labels = {}
        self.port_var = tk.StringVar(value="COM3")
        self.status_var = tk.StringVar(value="Desconectado")
        self.log_var = tk.StringVar(value="Pronto.")
        self.jog_speed_var = tk.StringVar(value="500")
        self.point_count_var = tk.StringVar(value="3")
        self.sequence_status_var = tk.StringVar(value="Nenhum ponto definido.")
        self.position_vars = {a: tk.StringVar(value="0.000 mm") for a in "XYZ"}
        self.calibration_vars = {a: tk.StringVar() for a in "XYZ"}
        self.point_entries = []
        self.point_dwell_entries = []
        self.z_down_mm_var = tk.StringVar(value="1.000")
        self.z_speed_var = tk.StringVar(value="500")
        self.z_retract_mm_var = tk.StringVar(value="1.000")
        self.z_dwell_s_var = tk.StringVar(value="1.000")
        self.cal_move_steps_var = tk.StringVar(value="1000")
        self.cal_move_speed_var = tk.StringVar(value="500")
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self._load_calibration()
        self._build()
        self._apply_theme()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self._poll_serial)

    def _scrollable_tab(self, notebook, padding=12):
        """Cria uma aba com rolagem vertical para telas menores e conteúdo longo."""
        page = ttk.Frame(notebook)
        page.rowconfigure(0, weight=1)
        page.columnconfigure(0, weight=1)

        canvas = tk.Canvas(page, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        content = ttk.Frame(canvas, padding=padding)
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")

        def update_scroll_region(_event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def fit_content_width(event):
            canvas.itemconfigure(window_id, width=event.width)

        content.bind("<Configure>", update_scroll_region)
        canvas.bind("<Configure>", fit_content_width)

        # A rolagem do mouse só é capturada quando o ponteiro está nesta aba.
        def wheel_on(_event=None):
            canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))
            canvas.bind_all("<Button-4>", lambda e: canvas.yview_scroll(-1, "units"))
            canvas.bind_all("<Button-5>", lambda e: canvas.yview_scroll(1, "units"))

        def wheel_off(_event=None):
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")

        canvas.bind("<Enter>", wheel_on)
        canvas.bind("<Leave>", wheel_off)
        return page, content

    def _build(self):
        self.header = tk.Frame(self.root)
        self.header.pack(fill="x", padx=20, pady=12)
        ttk.Button(self.header, text="Claro / Escuro", command=self.toggle_dark_mode).pack(side="right")
        c = ttk.LabelFrame(self.root, text=" Comunicação ", padding=11)
        c.pack(fill="x", padx=20, pady=4)
        self.connection = c
        ttk.Label(c, text="Porta:").grid(row=0, column=0, padx=6)
        ttk.Entry(c, textvariable=self.port_var, width=10).grid(row=0, column=1)
        self.connect_button = ttk.Button(c, text="Conectar", command=self.connect)
        self.connect_button.grid(row=0, column=2, padx=6)
        ttk.Button(c, text="Desconectar", command=self.disconnect).grid(row=0, column=3)
        self.status_label = tk.Label(c, textvariable=self.status_var, font=("Segoe UI", 10, "bold"))
        self.status_label.grid(row=0, column=4, padx=16)
        ttk.Button(c, text="Estado dos fins de curso", command=self.open_limit_window).grid(row=0, column=5, padx=(12, 4))

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=20, pady=8)
        # Abas longas usam uma área rolável: nenhum controle fica escondido
        # quando a janela está maximizada ou quando a resolução é menor.
        op_page, op = self._scrollable_tab(nb, padding=14)
        an_page, an = self._scrollable_tab(nb, padding=14)
        te = ttk.Frame(nb, padding=14)
        ca_page, ca = self._scrollable_tab(nb, padding=14)
        mp = ttk.Frame(nb, padding=0)
        nb.add(op_page, text="Operação")
        nb.add(an_page, text="Análise")
        nb.add(te, text="Terminal")
        nb.add(ca_page, text="Calibração")
        nb.add(mp, text="Mapa Espacial")
        self._operation(op)
        self._analysis(an)
        self._terminal(te)
        self._calibration(ca)
        self.spatial_map = SpatialMap(
            mp, self._colors,
            on_execute=self.execute_spatial_sequence,
            on_stop=self.stop_spatial_sequence,
            on_set_origin=self.set_spatial_origin,
        )
        self.spatial_map.update_limits(self.limit_states)

        self.footer = tk.Frame(self.root)
        self.footer.pack(fill="x", padx=20, pady=8)
        self.footer_label = tk.Label(self.footer, text="STATUS", font=("Segoe UI", 9, "bold"))
        self.footer_label.pack(side="left", padx=8)
        self.footer_message = tk.Label(self.footer, textvariable=self.log_var, anchor="w", font=("Segoe UI", 10))
        self.footer_message.pack(side="left", fill="x", expand=True)

    def _operation(self, p):
        pos = ttk.LabelFrame(p, text=" Posição estimada ")
        pos.pack(fill="x", pady=(0, 16))
        for col, a in enumerate("XYZ"):
            card = ttk.Frame(pos, padding=12)
            card.grid(row=0, column=col, padx=9, pady=9, sticky="nsew")
            ttk.Label(card, text=a, font=("Segoe UI", 14, "bold")).pack()
            ttk.Label(card, textvariable=self.position_vars[a], font=("Consolas", 17, "bold")).pack()
            pos.columnconfigure(col, weight=1)
        jog = ttk.LabelFrame(p, text=" JOG ")
        jog.pack(fill="x")
        ttk.Label(jog, text="Velocidade (passos/s):", font=("Segoe UI", 10)).grid(row=0, column=0, padx=8, pady=12)
        ttk.Entry(jog, textvariable=self.jog_speed_var, width=11, font=("Segoe UI", 10)).grid(row=0, column=1)
        ttk.Label(jog, text="Recomendado: 500 passos/s", font=("Segoe UI", 10, "bold")).grid(row=0, column=2, padx=14)
        for r, a in enumerate("XYZ", 2):
            ttk.Label(jog, text=a, font=("Segoe UI", 11, "bold")).grid(row=r, column=0, padx=8, pady=6)
            m = tk.Button(jog, text=f"{a} −", width=15, font=("Segoe UI", 10, "bold"), relief="flat", pady=5)
            q = tk.Button(jog, text=f"{a} +", width=15, font=("Segoe UI", 10, "bold"), relief="flat", pady=5)
            m.grid(row=r, column=1, padx=5, pady=5)
            q.grid(row=r, column=2, padx=5, pady=5)
            m.bind("<ButtonPress-1>", lambda e, x=a: self._jog_press(x, -1))
            m.bind("<ButtonRelease-1>", self._jog_release)
            q.bind("<ButtonPress-1>", lambda e, x=a: self._jog_press(x, 1))
            q.bind("<ButtonRelease-1>", self._jog_release)
        self.stop_button = tk.Button(p, text="PARAR", command=self.stop, font=("Segoe UI", 12, "bold"), relief="flat", pady=10)
        self.stop_button.pack(fill="x", pady=14)
        ttk.Button(p, text="Zerar posição", command=self.zero).pack()

    def set_spatial_origin(self):
        """Zera somente X e Y na posição física atual; não movimenta motores."""
        if not self.arduino or not self.arduino.is_connected:
            messagebox.showwarning("Origem manual", "Conecte o Arduino antes de definir a origem.")
            return
        if self.analysis_running or self.spatial_running:
            messagebox.showwarning("Origem manual", "Pare a sequência antes de redefinir a origem.")
            return
        confirmed = messagebox.askyesno(
            "Definir origem manual X/Y",
            "Posicione manualmente os eixos X e Y no ponto que será (0, 0).\n\n"
            "Esta ação zera SOMENTE os contadores X e Y. Não movimenta motores e não altera Z.\n\n"
            "Confirma que X e Y estão na posição física desejada?",
        )
        if not confirmed:
            return
        try:
            for axis in ("X", "Y"):
                response = self.arduino.send(f"ZERO {axis}")
                if response != "OK ZERO":
                    raise RuntimeError(f"Falha ao zerar {axis}: {response}")
                self.machine.zero(axis)
            self.spatial_origin_set = True
            self.refresh_positions()
            self.log_var.set("Origem manual X/Y definida. O eixo Z não foi alterado.")
            self.spatial_map.origin_button.configure(text="Origem X/Y definida")
        except Exception as exc:
            self.spatial_origin_set = False
            messagebox.showerror("Origem manual", str(exc))

    def execute_spatial_sequence(self, points):
        """Valida e inicia a sequência XY com o ciclo Z reutilizado da Análise."""
        if not self.arduino or not self.arduino.is_connected:
            messagebox.showwarning("Mapa espacial", "Conecte o Arduino primeiro.")
            return
        if not self.spatial_origin_set:
            messagebox.showwarning(
                "Mapa espacial",
                "Defina primeiro a origem manual de X/Y, posicionando fisicamente os dois eixos no zero desejado.",
            )
            return
        if self.analysis_running or self.spatial_running:
            return
        if not points:
            messagebox.showwarning("Mapa espacial", "Adicione pelo menos um ponto.")
            return
        if not self._apply_z_values(True):
            return

        try:
            down_steps = round(float(self.z_down_mm_var.get().replace(",", ".")) * self.machine.z.microsteps_per_mm)
            retract_steps = round(float(self.z_retract_mm_var.get().replace(",", ".")) * self.machine.z.microsteps_per_mm)
            if down_steps <= 0 or retract_steps <= 0:
                raise ValueError("Descida e recuo do Z precisam corresponder a pelo menos um passo.")
            validated = []
            for index, point in enumerate(points, 1):
                x = float(point["x"])
                y = float(point["y"])
                dwell = float(point["dwell"])
                if not all(math.isfinite(value) for value in (x, y, dwell)) or dwell < 0:
                    raise ValueError(f"Ponto {index}: X/Y devem ser finitos e o tempo deve ser >= 0.")
                if not self.spatial_map._inside_sample(x, y):
                    raise ValueError(f"Ponto {index}: X/Y está fora da geometria configurada.")
                # Os limites do firmware são +/- 10.000 passos a partir da origem.
                x_steps = round(abs(x) * self.machine.x.microsteps_per_mm)
                y_steps = round(abs(y) * self.machine.y.microsteps_per_mm)
                if x_steps > 10000 or y_steps > 10000:
                    raise ValueError(f"Ponto {index}: X ou Y excede o limite de software de 10.000 passos.")
                validated.append({"x": x, "y": y, "dwell": dwell})
        except (KeyError, TypeError, ValueError) as exc:
            messagebox.showerror("Pontos inválidos", str(exc))
            return

        if not messagebox.askyesno(
            "Confirmar sequência espacial",
            f"Serão executados {len(validated)} pontos XY, com um eixo por vez, a "
            f"{self.ANALYSIS_SPEED_STEPS_S} passos/s. Em cada ponto, o Z fará o mesmo ciclo da Análise "
            "(descer, aguardar o tempo individual e subir).\n\n"
            "Confirme a origem X/Y, os deslocamentos curtos e que a área está livre. "
            "O STOP virtual interrompe o movimento, mas não substitui uma parada de emergência física.\n\n"
            "Deseja iniciar?",
        ):
            return

        self.spatial_stop_event.clear()
        self.spatial_running = True
        self.spatial_map.set_running(True)
        self.log_var.set(f"Sequência espacial iniciada: {len(validated)} pontos.")
        threading.Thread(
            target=self._spatial_sequence_worker,
            args=(validated, down_steps, retract_steps),
            daemon=True,
        ).start()

    def _sync_spatial_position_from_firmware(self):
        """Sincroniza POS; X usa sinal invertido, igual ao movimento da Análise."""
        line = self.arduino.position()
        values = {}
        for token in line.split()[1:]:
            axis, raw = token.split("=")
            if axis in "XYZ":
                value = int(raw) / self.machine.get_axis(axis).microsteps_per_mm
                values[axis] = -value if axis == "X" else value
        if set(values) != set("XYZ"):
            raise RuntimeError(f"Resposta POS incompleta: {line}")
        for axis, value in values.items():
            self.machine.get_axis(axis).current_position_mm = value
        self.root.after(0, self.refresh_positions)

    def _spatial_sequence_worker(self, points, down_steps, retract_steps):
        try:
            self._sync_spatial_position_from_firmware()
            speed = self.ANALYSIS_SPEED_STEPS_S
            total = len(points)

            for index, point in enumerate(points, 1):
                if self.spatial_stop_event.is_set():
                    raise RuntimeError("Sequência interrompida pelo operador.")

                # XY são coordenadas absolutas; X mantém o sentido invertido da Análise.
                for axis, target in (("X", point["x"]), ("Y", point["y"])):
                    if self.spatial_stop_event.is_set():
                        raise RuntimeError("Sequência interrompida pelo operador.")
                    current = self.machine.get_axis(axis).current_position_mm
                    delta_steps = round((target - current) * self.machine.get_axis(axis).microsteps_per_mm)
                    if axis == "X":
                        delta_steps = -delta_steps
                    if delta_steps:
                        self.arduino.move_steps(axis, delta_steps, speed)
                        self._sync_spatial_position_from_firmware()

                if self.spatial_stop_event.is_set():
                    raise RuntimeError("Sequência interrompida antes do ciclo Z.")

                # Mesmo protocolo de aproximação, permanência e recuo usado pela Análise.
                contact_result = self.arduino.z_approach(down_steps, speed, retract_steps)
                valid_arrivals = (
                    "Z_APPROACH_READY MAX_STEPS",
                    "Z_APPROACH_READY LIMIT_TOP",
                    "Z_APPROACH_READY LIMIT_BOTTOM",
                    "Z_APPROACH_READY LIMIT",
                )
                if not any(contact_result.startswith(reason) for reason in valid_arrivals):
                    raise RuntimeError(
                        "O Arduino não confirmou uma chegada válida do eixo Z. "
                        f"Resposta: {contact_result}"
                    )

                dwell_s = point["dwell"]
                self.root.after(
                    0,
                    lambda i=index, n=total, p=point, d=dwell_s: self.log_var.set(
                        f"Mapa espacial: ponto {i}/{n} — X={p['x']:.3f}, Y={p['y']:.3f} mm; "
                        f"permanência {d:g} s."
                    ),
                )
                deadline = time.monotonic() + dwell_s
                while time.monotonic() < deadline:
                    if self.spatial_stop_event.is_set():
                        raise RuntimeError("Sequência interrompida durante a permanência do Z.")
                    time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))

                if self.spatial_stop_event.is_set():
                    raise RuntimeError("Sequência interrompida antes do recuo do Z.")
                self.arduino.z_retract(retract_steps, speed)
                self._sync_spatial_position_from_firmware()
                self.root.after(
                    0,
                    lambda i=index, n=total: self.sequence_status_var.set(f"Mapa espacial: {i}/{n}"),
                )

            self.root.after(0, lambda: self._spatial_sequence_finished(True, None))
        except Exception as exc:
            try:
                self.arduino.stop()
            except Exception:
                pass
            # Depois de uma parada durante um movimento, POS é a referência
            # para atualizar a posição parcial realmente alcançada pelo firmware.
            try:
                if self.arduino and self.arduino.is_connected:
                    self._sync_spatial_position_from_firmware()
            except Exception:
                pass
            error = (
                "Sequência interrompida pelo operador."
                if self.spatial_stop_event.is_set()
                else str(exc)
            )
            self.root.after(0, lambda error=error: self._spatial_sequence_finished(False, error))

    def stop_spatial_sequence(self):
        if not self.spatial_running:
            return
        self.spatial_stop_event.set()
        if self.arduino and self.arduino.is_connected:
            try:
                self.arduino.stop()
                self.log_var.set("STOP virtual enviado. A sequência não avançará para o próximo movimento.")
            except Exception as exc:
                self.log_var.set(f"Falha ao enviar STOP: {exc}")

    def _spatial_sequence_finished(self, success, error):
        self.spatial_running = False
        self.spatial_map.set_running(False)
        self.last_limits_request = 0.0
        self.sequence_status_var.set("Mapa espacial concluído." if success else "Mapa espacial interrompido.")
        self.log_var.set(
            "Sequência espacial concluída."
            if success
            else f"Sequência espacial interrompida: {error or 'erro'}"
        )
        self.refresh_positions()
        if not success and error and "interrompida" not in error.lower():
            messagebox.showerror("Mapa espacial", error)

    def _analysis(self, p):
        ttk.Label(p, text="Análise por pontos", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(p, text="Velocidade fixa da análise: 500 steps/s nos eixos X e Z.").pack(anchor="w", pady=(4, 0))
        setup = ttk.LabelFrame(p, text=" Pontos ", padding=8)
        setup.pack(fill="x", pady=13)
        ttk.Label(setup, text="Quantidade:", font=("Segoe UI", 10)).pack(side="left", padx=12)
        ttk.Spinbox(setup, from_=1, to=100, width=8, textvariable=self.point_count_var).pack(side="left")
        ttk.Button(setup, text="Criar", command=self.create_point_fields).pack(side="left", padx=10)
        ttk.Button(setup, text="Limpar", command=self.clear_points).pack(side="left")
        self.point_table = ttk.LabelFrame(p, text=" Posições X ", padding=6)
        self.point_table.pack(fill="both", expand=True)
        ttk.Label(self.point_table, text="Ponto", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, padx=45, pady=9)
        ttk.Label(self.point_table, text="X (mm)", font=("Segoe UI", 10, "bold")).grid(row=0, column=1, padx=45, pady=9)
        self.point_table.columnconfigure(0, weight=1)
        self.point_table.columnconfigure(1, weight=1)
        a = ttk.Frame(p)
        a.pack(fill="x", pady=11)
        ttk.Label(a, textvariable=self.sequence_status_var, font=("Segoe UI", 10)).pack(side="left")
        self.execute_button = ttk.Button(a, text="EXECUTAR", command=self.execute_analysis, state="disabled")
        self.execute_button.pack(side="right")

    def create_point_fields(self):
        try:
            n = int(self.point_count_var.get())
            assert 1 <= n <= 100
        except (ValueError, AssertionError):
            messagebox.showerror("Pontos", "Quantidade inválida.")
            return
        for w in self.point_table.winfo_children():
            if int(w.grid_info().get("row", 0)) > 0:
                w.destroy()
        self.point_entries = []
        for r in range(1, n + 1):
            ttk.Label(self.point_table, text=str(r), font=("Segoe UI", 10)).grid(row=r, column=0, pady=6)
            e = tk.Entry(self.point_table, width=16, justify="center", font=("Segoe UI", 10))
            e.grid(row=r, column=1, pady=6)
            self.point_entries.append(e)
        if self.point_entries:
            self.point_entries[0].focus_set()
        self.sequence_status_var.set(f"{n} pontos.")
        self.execute_button.configure(state="normal")

    def clear_points(self):
        # Remove também os rótulos "Ponto N", não apenas os campos editáveis.
        # A tabela pode ser a versão rolável (run_gui.py) ou a versão interna.
        if hasattr(self, "point_scroll_frame"):
            for widget in self.point_scroll_frame.winfo_children():
                if widget.grid_info().get("row") != "0":
                    widget.destroy()
        elif hasattr(self, "point_table"):
            for widget in self.point_table.winfo_children():
                try:
                    if int(widget.grid_info().get("row", 0)) > 0:
                        widget.destroy()
                except (ValueError, tk.TclError):
                    pass
        self.point_entries = []
        self.point_dwell_entries = []
        self.sequence.clear()
        self.sequence_status_var.set("Nenhum ponto definido.")
        self.execute_button.configure(state="disabled")

    def execute_analysis(self):
        # Captura todos os valores antes de iniciar a thread; mudanças na GUI
        # durante a execução não alteram a sequência que já foi validada.
        # Se o tempo-base da aba Calibração mudou depois de criar os pontos,
        # atualiza somente os campos que ainda conservam o valor-base anterior.
        current_base_dwell = self.z_dwell_s_var.get().strip()
        previous_base_dwell = getattr(self, "point_dwell_default", current_base_dwell)
        for entry in self.point_dwell_entries:
            if entry.get().strip() == previous_base_dwell:
                entry.delete(0, tk.END)
                entry.insert(0, current_base_dwell)
        self.point_dwell_default = current_base_dwell
        try:
            points = [float(e.get().strip().replace(",", ".")) for e in self.point_entries]
            dwell_times = [float(e.get().strip().replace(",", ".")) for e in self.point_dwell_entries]
            if not points or len(points) != len(dwell_times):
                raise ValueError
            if not all(math.isfinite(x) for x in points):
                raise ValueError("As posições X precisam ser números finitos.")
            if not all(math.isfinite(t) and t >= 0 for t in dwell_times):
                raise ValueError("Cada permanência deve ser um número finito maior ou igual a zero.")
        except ValueError as exc:
            detail = str(exc) or "Preencha todos os X e tempos de permanência com números válidos."
            messagebox.showerror("Pontos", detail)
            return
        if not self.arduino or not self.arduino.is_connected:
            messagebox.showwarning("Análise", "Conecte o Arduino.")
            return
        if not self._apply_z_values(True):
            return
        self.sequence.set_points(points)
        self.analysis_running = True
        self.execute_button.configure(state="disabled")
        threading.Thread(target=self._analysis_worker, args=(points, dwell_times), daemon=True).start()

    def _analysis_worker(self, points, dwell_times):
        try:
            current = self.machine.x.current_position_mm
            down = round(float(self.z_down_mm_var.get().replace(",", ".")) * self.machine.z.microsteps_per_mm)
            retract = round(float(self.z_retract_mm_var.get().replace(",", ".")) * self.machine.z.microsteps_per_mm)
            # A análise usa 500 steps/s em todos os movimentos X e Z,
            # independentemente da velocidade configurada para JOG/calibração.
            speed = self.ANALYSIS_SPEED_STEPS_S
            for i, target in enumerate(points, 1):
                steps = -round((target - current) * self.machine.x.microsteps_per_mm)
                if steps:
                    self.arduino.move_steps("X", steps, self.ANALYSIS_SPEED_STEPS_S)
                # A chegada pode ocorrer de duas formas:
                # 1) o Z completa a descida em milimetros programada (MAX_STEPS);
                # 2) um dos botoes e acionado antes da distancia terminar.
                # Nos dois casos, a permanencia individual comeca neste ponto.
                contact_result = self.arduino.z_approach(down, speed, retract)
                valid_arrivals = (
                    "Z_APPROACH_READY MAX_STEPS",
                    "Z_APPROACH_READY LIMIT_TOP",
                    "Z_APPROACH_READY LIMIT_BOTTOM",
                    "Z_APPROACH_READY LIMIT",
                )
                if not any(contact_result.startswith(reason) for reason in valid_arrivals):
                    raise RuntimeError(
                        "O Arduino nao confirmou uma chegada valida do eixo Z. "
                        "A subida automatica nao foi iniciada. "
                        f"Resposta: {contact_result}"
                    )

                # A permanencia individual comeca depois da distancia ou do botao.
                # O status deixa visivel o tempo efetivamente aguardado em cada ponto.
                dwell_s = dwell_times[i - 1]
                self.root.after(
                    0,
                    lambda i=i, dwell_s=dwell_s: self.log_var.set(
                        f"Ponto {i}: permanência de {dwell_s:g} s."
                    ),
                )
                # Espera bloqueante nesta thread de trabalho: nenhum ponto seguinte
                # pode começar antes de terminar o tempo de permanência.
                deadline = time.monotonic() + dwell_s
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    time.sleep(min(remaining, 0.1))

                # Depois da espera, o Z sobe pela distância configurada.
                self.arduino.z_retract(retract, self.ANALYSIS_SPEED_STEPS_S)
                self._apply_position_line(self.arduino.position())
                current = target
                self.root.after(0, lambda i=i, n=len(points): self._progress(i, n))
            self.root.after(0, lambda: self._finished(True, None))
        except Exception as e:
            try:
                self.arduino.stop()
            except Exception:
                pass
            self.root.after(0, lambda: self._finished(False, str(e)))

    def _progress(self, i, n):
        self.sequence_status_var.set(f"Ponto {i}/{n}")
        self.log_var.set(f"Ponto {i}/{n} concluído.")
        self.refresh_positions()

    def _finished(self, ok, error):
        self.analysis_running = False
        self.execute_button.configure(state="normal")
        self.sequence_status_var.set("Análise concluída." if ok else "Análise interrompida.")
        self.log_var.set("Análise executada." if ok else "Análise interrompida.")
        if not ok:
            messagebox.showerror("Análise", error or "Erro")

    def _calibration(self, p):
        ttk.Label(p, text="Calibração", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        a = ttk.LabelFrame(p, text=" Passos por milímetro ", padding=8)
        a.pack(fill="x", pady=12)
        for r, x in enumerate("XYZ"):
            ttk.Label(a, text=x, font=("Segoe UI", 10, "bold")).grid(row=r, column=0, padx=30, pady=7)
            ttk.Entry(a, textvariable=self.calibration_vars[x], width=19, font=("Segoe UI", 10)).grid(row=r, column=1, pady=7)
        move = ttk.LabelFrame(p, text=" Movimento por passos ", padding=8)
        move.pack(fill="x", pady=(0, 10))
        ttk.Label(move, text="Passos:").grid(row=0, column=0, padx=8, pady=6)
        ttk.Entry(move, textvariable=self.cal_move_steps_var, width=10).grid(row=0, column=1, padx=4)
        ttk.Label(move, text="Velocidade (passos/s):").grid(row=0, column=2, padx=(14, 8))
        ttk.Entry(move, textvariable=self.cal_move_speed_var, width=10).grid(row=0, column=3, padx=4)
        ttk.Label(move, text="Comando equivalente: MOVE EIXO ±passos velocidade").grid(row=0, column=4, padx=14)
        for col, axis in enumerate("XYZ"):
            ttk.Label(move, text=axis, font=("Segoe UI", 10, "bold")).grid(row=1, column=col * 2, padx=5, pady=7)
            ttk.Button(move, text=f"{axis} −", command=lambda a=axis: self._calibration_move(a, -1)).grid(row=1, column=col * 2 + 1, padx=3)
            ttk.Button(move, text=f"{axis} +", command=lambda a=axis: self._calibration_move(a, 1)).grid(row=2, column=col * 2 + 1, padx=3)
        z = ttk.LabelFrame(p, text=" Parâmetros do Z ", padding=8)
        z.pack(fill="x")
        fields = [("Descida máxima (mm)", self.z_down_mm_var), ("Velocidade de descida (passos/s)", self.z_speed_var), ("Recuo após contato (mm)", self.z_retract_mm_var), ("Tempo de permanência embaixo (s)", self.z_dwell_s_var)]
        for r, (label, var) in enumerate(fields):
            ttk.Label(z, text=label, font=("Segoe UI", 10)).grid(row=r, column=0, padx=12, pady=9, sticky="w")
            ttk.Entry(z, textvariable=var, width=19, font=("Segoe UI", 10)).grid(row=r, column=1, padx=12, pady=9)
        b = ttk.Frame(p); b.pack(pady=13)
        ttk.Button(b, text="Aplicar", command=self.apply_calibration).pack(side="left")
        ttk.Button(b, text="Salvar", command=self.save_calibration).pack(side="left", padx=8)
        ttk.Button(b, text="Recarregar", command=self._reload_calibration).pack(side="left")

    def _calibration_move(self, axis, direction):
        if self.analysis_running:
            self.log_var.set("Análise em execução."); return
        if not self.arduino or not self.arduino.is_connected:
            messagebox.showwarning("Calibração", "Conecte o Arduino primeiro."); return
        try:
            steps = int(self.cal_move_steps_var.get()); speed = int(self.cal_move_speed_var.get())
            if steps <= 0 or speed <= 0 or speed > 10000: raise ValueError
        except ValueError:
            messagebox.showerror("Calibração", "Passos devem ser > 0 e velocidade entre 1 e 10000 passos/s."); return
        signed_steps = steps if direction > 0 else -steps
        try:
            self._send_jog_stop(); self.arduino.move_steps(axis, signed_steps, speed)
            self._apply_position_line(self.arduino.position()); self.log_var.set(f"MOVE {axis} {signed_steps} {speed} executado.")
        except Exception as e:
            self.log_var.set(f"Erro no MOVE {axis}: {e}"); messagebox.showerror("Calibração", str(e))

    def _apply_z_values(self, show=False):
        try:
            d = float(self.z_down_mm_var.get().replace(",", ".")); s = int(self.z_speed_var.get()); r = float(self.z_retract_mm_var.get().replace(",", ".")); t = float(self.z_dwell_s_var.get().replace(",", "."))
            assert d > 0 and s > 0 and r > 0 and t >= 0; return True
        except (ValueError, AssertionError):
            if show: messagebox.showerror("Calibração", "Parâmetros do Z inválidos.")
            return False

    def apply_calibration(self):
        try:
            for a in "XYZ":
                v = float(self.calibration_vars[a].get().replace(",", ".")); assert v > 0; self.machine.get_axis(a).set_calibration(v)
            return self._apply_z_values(True)
        except (ValueError, AssertionError):
            messagebox.showerror("Calibração", "Passos/mm inválidos."); return False

    def save_calibration(self):
        if not self.apply_calibration(): return
        d = {"axes_steps_per_mm": {a: self.machine.get_axis(a).microsteps_per_mm for a in "XYZ"}, "z_approach": {"down_mm": float(self.z_down_mm_var.get().replace(",", ".")), "speed_steps_s": int(self.z_speed_var.get()), "retract_mm": float(self.z_retract_mm_var.get().replace(",", ".")), "dwell_s": float(self.z_dwell_s_var.get().replace(",", "."))}}
        CONFIG_FILE.write_text(json.dumps(d, indent=2), encoding="utf-8"); self.log_var.set("Calibração salva.")

    def _load_calibration(self):
        for a in "XYZ": self.calibration_vars[a].set(f"{self.machine.get_axis(a).microsteps_per_mm:.6f}")
        if not CONFIG_FILE.exists(): return
        try:
            d = json.loads(CONFIG_FILE.read_text(encoding="utf-8")); axes = d.get("axes_steps_per_mm", {}); z = d.get("z_approach", {})
            for a in "XYZ":
                if a in axes: self.machine.get_axis(a).set_calibration(float(axes[a])); self.calibration_vars[a].set(str(axes[a]))
            if "down_mm" in z: self.z_down_mm_var.set(str(z["down_mm"]))
            if "speed_steps_s" in z: self.z_speed_var.set(str(z["speed_steps_s"]))
            if "retract_mm" in z: self.z_retract_mm_var.set(str(z["retract_mm"]))
            if "dwell_s" in z: self.z_dwell_s_var.set(str(z["dwell_s"]))
        except Exception: pass

    def _reload_calibration(self): self._load_calibration(); self.log_var.set("Calibração recarregada.")

    def _terminal(self, p):
        ttk.Label(p, text="Terminal", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        self.terminal_history = tk.Text(p, font=("Consolas", 11), relief="flat"); self.terminal_history.pack(fill="both", expand=True)
        line = tk.Frame(p); line.pack(fill="x", pady=9)
        self.terminal_prompt = tk.Label(line, text="»", font=("Consolas", 15, "bold")); self.terminal_prompt.pack(side="left")
        self.terminal_command = tk.Entry(line, font=("Consolas", 12)); self.terminal_command.pack(side="left", fill="x", expand=True, ipady=6)
        self.terminal_command.bind("<Return>", lambda e: (self.send_terminal_command(), "break")[1])
        ttk.Button(line, text="Enviar", command=self.send_terminal_command).pack(side="left", padx=7)
        ttk.Button(line, text="Limpar", command=lambda: self.terminal_history.delete("1.0", tk.END)).pack(side="left")
        self._terminal_write("Terminal pronto.")

    def _terminal_write(self, text):
        self.terminal_history.insert(tk.END, text + "\n"); self.terminal_history.see(tk.END)

    def send_terminal_command(self):
        command = self.terminal_command.get().strip()
        if not command: return
        self.terminal_command.delete(0, tk.END); self._terminal_write("» " + command)
        if not self.arduino or not self.arduino.is_connected: self._terminal_write("Arduino não conectado."); return
        try: self._terminal_write(self.arduino.send(command))
        except Exception as e: self._terminal_write("ERRO: " + str(e))

    def _poll_serial(self):
        # A leitura serial é centralizada aqui. Durante movimentos automáticos,
        # o worker é o único consumidor da fila para não misturar respostas.
        if self.arduino and self.arduino.is_connected and not self.analysis_running and not self.spatial_running:
            try:
                now = time.monotonic()
                if now - self.last_pos_request > 0.25:
                    self.arduino.request_position()
                    self.last_pos_request = now
                if now - self.last_limits_request > 0.50:
                    self.arduino.send_nowait("LIMITS")
                    self.last_limits_request = now

                for line in self.arduino.read_available():
                    if line.startswith("BUTTON TOP=") or line.startswith("BUTTON BOTTOM="):
                        self._update_limit_from_button_line(line)
                    elif line.startswith("LIMITS "):
                        self._update_limit_from_limits_line(line)
                    elif line.startswith("POS "):
                        self._apply_position_line(line)
                    else:
                        self._terminal_write(line)
            except Exception as exc:
                self._terminal_write("SERIAL ERROR: " + str(exc))
        self.root.after(100, self._poll_serial)

    def _parse_limit_fields(self, tokens):
        fields = {}
        for token in tokens:
            if "=" in token:
                key, value = token.split("=", 1)
                fields[key] = value

        # O firmware atual informa os seis fins de curso. TOP/BOTTOM são
        # aceitos também para manter compatibilidade com versões anteriores.
        for key in self.limit_states:
            if key in fields:
                self.limit_states[key] = fields[key] == "PRESSED"

        if "Z_MINUS" not in fields and "TOP" in fields:
            self.limit_states["Z_MINUS"] = fields["TOP"] == "PRESSED"
        if "Z_PLUS" not in fields and "BOTTOM" in fields:
            self.limit_states["Z_PLUS"] = fields["BOTTOM"] == "PRESSED"

        self._refresh_limit_indicators()

    def _update_limit_from_button_line(self, line):
        self._parse_limit_fields(line.split()[1:])

    def _update_limit_from_limits_line(self, line):
        self._parse_limit_fields(line.split()[1:])

    def _refresh_limit_indicators(self):
        for key, state in self.limit_states.items():
            label = "DESCONHECIDO" if state is None else ("ACIONADO" if state else "LIVRE")
            self.limit_status_vars[key].set(label)

            widget = self.limit_status_labels.get(key)
            if widget is not None and widget.winfo_exists():
                colors = self._colors()
                if state is True:
                    widget.configure(bg=colors["danger"], fg="white")
                elif state is False:
                    widget.configure(bg=colors["field"], fg=colors["text"])
                else:
                    widget.configure(bg=colors["panel"], fg=colors["border"])

        if hasattr(self, "spatial_map"):
            self.spatial_map.update_limits(self.limit_states)

    def _reset_limit_indicators(self):
        for key in self.limit_states:
            self.limit_states[key] = None
        self._refresh_limit_indicators()

    def open_limit_window(self):
        if self.limit_window is not None and self.limit_window.winfo_exists():
            self.limit_window.lift()
            return

        self.limit_window = tk.Toplevel(self.root)
        self.limit_window.title("Estado dos fins de curso")
        self.limit_window.resizable(False, False)
        frame = ttk.Frame(self.limit_window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text="Monitor dos seis fins de curso",
            font=("Segoe UI", 13, "bold"),
        ).pack(pady=(0, 10))

        pins = {
            "X_PLUS": ("X+", "D9"),
            "X_MINUS": ("X−", "A0"),
            "Y_PLUS": ("Y+", "D10"),
            "Y_MINUS": ("Y−", "A1"),
            "Z_PLUS": ("Z+", "D11"),
            "Z_MINUS": ("Z−", "A2"),
        }
        self.limit_status_labels = {}
        for axis in ("X", "Y", "Z"):
            group = ttk.LabelFrame(frame, text=f" Eixo {axis} ", padding=8)
            group.pack(fill="x", pady=4)
            for column, suffix in enumerate(("PLUS", "MINUS")):
                key = f"{axis}_{suffix}"
                direction, pin = pins[key]
                card = ttk.Frame(group, padding=4)
                card.grid(row=0, column=column, padx=5, sticky="ew")
                group.columnconfigure(column, weight=1)
                ttk.Label(card, text=f"{direction} — {pin}", font=("Segoe UI", 10, "bold")).pack()
                indicator = tk.Label(
                    card,
                    textvariable=self.limit_status_vars[key],
                    width=14,
                    font=("Segoe UI", 10, "bold"),
                    relief="solid",
                    bd=1,
                )
                indicator.pack(fill="x", pady=(4, 0))
                self.limit_status_labels[key] = indicator

        ttk.Label(
            frame,
            text="Atualização automática quando a máquina está parada.\n"
                 "Durante uma sequência, a proteção continua no Arduino.",
            justify="center",
        ).pack(pady=(10, 0))
        self.limit_window.protocol("WM_DELETE_WINDOW", self.close_limit_window)
        self._refresh_limit_indicators()

    def close_limit_window(self):
        if self.limit_window is not None and self.limit_window.winfo_exists():
            self.limit_window.destroy()
        self.limit_window = None
        self.limit_status_labels = {}

    def _apply_position_line(self, line):
        """Converte a contagem do firmware para coordenadas físicas da GUI.

        O sentido elétrico do motor X é invertido no firmware. Por isso,
        o sinal da contagem X precisa ser invertido também na leitura, assim
        como já é feito pelo sincronismo usado no mapa espacial.
        """
        try:
            for token in line.split()[1:]:
                axis, raw = token.split("=")
                if axis in self.machine.axes:
                    value = int(raw) / self.machine.get_axis(axis).microsteps_per_mm
                    self.machine.get_axis(axis).current_position_mm = -value if axis == "X" else value
            self.refresh_positions()
        except (ValueError, IndexError):
            pass

    def refresh_positions(self):
        for a, value in self.machine.positions().items(): self.position_vars[a].set(f"{value:.3f} mm")

    def _jog_press(self, axis, direction):
        if self.analysis_running or self.spatial_running: return
        if not self.arduino or not self.arduino.is_connected: self.log_var.set("Conecte o Arduino."); return
        try:
            speed = int(self.jog_speed_var.get()); assert 1 <= speed <= 10000
        except (ValueError, AssertionError): messagebox.showerror("JOG", "Velocidade entre 1 e 10000 passos/s."); return
        self._send_jog_stop(); self.jog_axis = axis; self.jog_direction = -direction if axis == "X" else direction
        self.arduino.jog_start(axis, self.jog_direction, speed); self._schedule_jog_refresh()

    def _schedule_jog_refresh(self):
        if self.jog_axis is not None: self.jog_refresh_id = self.root.after(100, self._refresh_jog)

    def _refresh_jog(self):
        self.jog_refresh_id = None
        if self.jog_axis is None or not self.arduino or not self.arduino.is_connected: return
        try: self.arduino.jog_start(self.jog_axis, self.jog_direction, int(self.jog_speed_var.get())); self._schedule_jog_refresh()
        except Exception: self._send_jog_stop()

    def _jog_release(self, event=None): self._send_jog_stop()

    def _send_jog_stop(self):
        if self.jog_refresh_id:
            try: self.root.after_cancel(self.jog_refresh_id)
            except Exception: pass
            self.jog_refresh_id = None
        if self.arduino and self.arduino.is_connected:
            try: self.arduino.jog_stop()
            except Exception: pass
        self.jog_axis = None; self.jog_direction = 0

    def stop(self):
        self._send_jog_stop()
        if self.spatial_running:
            self.stop_spatial_sequence()
        if self.arduino and self.arduino.is_connected: self.arduino.stop()
        self.log_var.set("STOP enviado.")

    def connect(self):
        if self.arduino and self.arduino.is_connected: return
        # Reinicialização/conexão serial não preserva uma origem absoluta confiável.
        self.spatial_origin_set = False
        self._reset_limit_indicators()
        if hasattr(self, "spatial_map"):
            self.spatial_map.origin_button.configure(text="Definir origem manual X/Y")
        try:
            self.arduino = ArduinoController(self.port_var.get().strip()); self.arduino.connect()
            self.last_limits_request = 0.0
            self.status_var.set("Conectado — " + self.arduino.port); self.connect_button.configure(state="disabled")
        except Exception as e:
            self.status_var.set("Falha na conexão"); messagebox.showerror("Arduino", str(e))

    def disconnect(self):
        self.spatial_origin_set = False
        if hasattr(self, "spatial_map"):
            self.spatial_map.origin_button.configure(text="Definir origem manual X/Y/Z")
        self._send_jog_stop(); self.close_limit_window()
        if self.arduino:
            try: self.arduino.disconnect()
            except Exception: pass
        self.arduino = None
        self._reset_limit_indicators()
        self.status_var.set("Desconectado"); self.connect_button.configure(state="normal")

    def zero(self):
        if not self.arduino or not self.arduino.is_connected: messagebox.showwarning("ZERO", "Conecte o Arduino primeiro."); return
        try: self.arduino.send("ZERO"); self.machine.zero(); self.refresh_positions()
        except Exception as e: messagebox.showerror("ZERO", str(e))

    def _colors(self): return self.DARK if self.dark_mode else self.LIGHT

    def toggle_dark_mode(self):
        self.dark_mode = not self.dark_mode; self._apply_theme()
        if hasattr(self, "spatial_map"): self.spatial_map.refresh_theme()

    def _apply_theme(self):
        c = self._colors(); self.root.configure(bg=c["bg"]); self.header.configure(bg=c["bg"]); self.footer.configure(bg=c["bg"])
        self.footer_label.configure(bg=c["bg"], fg=c["accent"]); self.footer_message.configure(bg=c["bg"], fg=c["text"]); self.status_label.configure(bg=c["panel"], fg=c["accent"])
        self.stop_button.configure(bg=c["danger"], fg="white", activebackground=c["danger"], activeforeground="white")
        self.terminal_prompt.configure(bg=c["panel"], fg=c["accent"]); self.terminal_history.configure(bg=c["field"], fg=c["text"], insertbackground=c["text"]); self.terminal_command.configure(bg=c["field"], fg=c["text"], insertbackground=c["text"])
        self.style.configure(".", background=c["panel"], foreground=c["text"], fieldbackground=c["field"], font=("Segoe UI", 10)); self.style.configure("TFrame", background=c["panel"])
        self.style.configure("TLabel", background=c["panel"], foreground=c["text"], font=("Segoe UI", 10)); self.style.configure("TLabelframe", background=c["panel"], foreground=c["text"], bordercolor=c["border"]); self.style.configure("TLabelframe.Label", background=c["panel"], foreground=c["text"], font=("Segoe UI", 10, "bold"))
        self.style.configure("TButton", background=c["panel"], foreground=c["text"], font=("Segoe UI", 10, "bold"), padding=(10, 6)); self.style.map("TButton", background=[("active", c["field"])], foreground=[("active", c["text"])])
        self.style.configure("TNotebook", background=c["bg"], borderwidth=0); self.style.configure("TNotebook.Tab", background=c["field"], foreground=c["text"], padding=(14, 8), font=("Segoe UI", 10, "bold")); self.style.map("TNotebook.Tab", background=[("selected", c["panel"])], foreground=[("selected", c["text"])])

    def close(self):
        self.close_limit_window(); self._send_jog_stop(); self.disconnect(); self.root.destroy()


def main():
    root = tk.Tk(); MainWindow(root); root.mainloop()


if __name__ == "__main__": main()

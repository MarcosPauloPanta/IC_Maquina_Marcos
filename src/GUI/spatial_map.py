from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk


class SpatialMap:
    """Mapa 2D do corpo de prova. Nenhum clique aqui movimenta a máquina."""

    DEFAULT_SIZE_MM = 35.74

    def __init__(self, parent, colors_getter, on_execute=None, on_stop=None, on_set_origin=None):
        self.parent = parent
        self.colors_getter = colors_getter
        self.on_execute = on_execute
        self.on_stop = on_stop
        self.on_set_origin = on_set_origin
        self.running = False
        self.points: list[dict[str, float]] = []
        self.selected_index: int | None = None
        self.shape_var = tk.StringVar(value="Círculo")
        self.size_var = tk.StringVar(value=f"{self.DEFAULT_SIZE_MM:.2f}")
        self.zoom_var = tk.DoubleVar(value=1.0)
        self.canvas_size = 390
        self.margin = 38
        self.base_sample_px = 310

        self.outer = ttk.Frame(parent)
        self.outer.pack(fill="both", expand=True)
        self.page_canvas = tk.Canvas(self.outer, highlightthickness=0, bd=0)
        self.page_scroll = ttk.Scrollbar(self.outer, orient="vertical", command=self.page_canvas.yview)
        self.page = ttk.Frame(self.page_canvas, padding=8)
        self.page_window = self.page_canvas.create_window((0, 0), window=self.page, anchor="nw")
        self.page_canvas.configure(yscrollcommand=self.page_scroll.set)
        self.page_canvas.pack(side="left", fill="both", expand=True)
        self.page_scroll.pack(side="right", fill="y")
        self.page.bind("<Configure>", lambda _e: self.page_canvas.configure(scrollregion=self.page_canvas.bbox("all")))
        self.page_canvas.bind("<Configure>", self._resize_page)
        self.page_canvas.bind_all("<MouseWheel>", self._scroll_page, add="+")

        header = ttk.Frame(self.page)
        header.pack(fill="x", pady=(0, 5))
        ttk.Label(header, text="Mapa Espacial", font=("Segoe UI", 14, "bold")).pack(side="left")

        # Indicadores somente de leitura: o estado vem do comando LIMITS do Arduino.
        limits_frame = ttk.LabelFrame(self.page, text=" Fins de curso físicos ", padding=5)
        limits_frame.pack(fill="x", pady=(0, 7))
        self.limit_indicators = {}
        self.current_limit_states = {
            key: None
            for key in ("X_PLUS", "X_MINUS", "Y_PLUS", "Y_MINUS", "Z_PLUS", "Z_MINUS")
        }
        limit_titles = (
            ("X_PLUS", "X+ · D9"),
            ("X_MINUS", "X− · A0"),
            ("Y_PLUS", "Y+ · D10"),
            ("Y_MINUS", "Y− · A1"),
            ("Z_PLUS", "Z+ · D11"),
            ("Z_MINUS", "Z− · A2"),
        )
        for column, (key, title) in enumerate(limit_titles):
            indicator = tk.Label(
                limits_frame,
                text=f"{title}: DESCONHECIDO",
                font=("Segoe UI", 8, "bold"),
                padx=5,
                pady=6,
                relief="solid",
                bd=1,
            )
            indicator.grid(row=0, column=column, padx=2, sticky="ew")
            limits_frame.columnconfigure(column, weight=1)
            self.limit_indicators[key] = indicator

        geometry = ttk.LabelFrame(self.page, text=" Corpo de prova ", padding=6)
        geometry.pack(fill="x", pady=(0, 7))
        ttk.Label(geometry, text="Formato:").pack(side="left", padx=(0, 5))
        shape = ttk.Combobox(geometry, textvariable=self.shape_var, values=("Círculo", "Quadrado"), state="readonly", width=10)
        shape.pack(side="left")
        shape.bind("<<ComboboxSelected>>", lambda _event: self._geometry_changed())
        ttk.Label(geometry, text="Diâmetro / lado (mm):").pack(side="left", padx=(12, 5))
        ttk.Entry(geometry, textvariable=self.size_var, width=10).pack(side="left")
        ttk.Button(geometry, text="Aplicar", command=self._geometry_changed).pack(side="left", padx=6)
        self.geometry_info = ttk.Label(geometry, text="Centro: X = 0 / Y = 0")
        self.geometry_info.pack(side="left", padx=8)

        zoom_frame = ttk.LabelFrame(self.page, text=" Escala do mapa ", padding=5)
        zoom_frame.pack(fill="x", pady=(0, 7))
        ttk.Label(zoom_frame, text="Pequeno").pack(side="left")
        self.zoom_scale = ttk.Scale(zoom_frame, from_=0.75, to=8.0, variable=self.zoom_var, command=self._zoom_changed)
        self.zoom_scale.pack(side="left", fill="x", expand=True, padx=8)
        self.zoom_value_label = ttk.Label(zoom_frame, text="1.00×", width=7, anchor="center")
        self.zoom_value_label.pack(side="left")
        ttk.Label(zoom_frame, text="Grande").pack(side="left", padx=(4, 0))

        body = ttk.Frame(self.page)
        body.pack(fill="both", expand=True)

        map_frame = ttk.Frame(body)
        map_frame.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.canvas = tk.Canvas(map_frame, width=self.canvas_size, height=self.canvas_size, highlightthickness=1, relief="flat")
        self.map_xscroll = ttk.Scrollbar(map_frame, orient="horizontal", command=self.canvas.xview)
        self.map_yscroll = ttk.Scrollbar(map_frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=self.map_xscroll.set, yscrollcommand=self.map_yscroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.map_yscroll.grid(row=0, column=1, sticky="ns")
        self.map_xscroll.grid(row=1, column=0, sticky="ew")
        map_frame.rowconfigure(0, weight=1)
        map_frame.columnconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", self._on_left_click)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.canvas.bind("<Configure>", lambda _event: self._draw())

        side = ttk.LabelFrame(body, text=" Pontos ", padding=6)
        side.pack(side="right", fill="y")
        self.count_var = tk.StringVar(value="0 pontos")
        ttk.Label(side, textvariable=self.count_var, font=("Segoe UI", 10, "bold")).pack(pady=(0, 5))
        ttk.Label(side, text="Ponto | X (mm) | Y (mm) | espera (s)", font=("Segoe UI", 8, "bold")).pack(pady=(0, 3))

        list_frame = ttk.Frame(side)
        list_frame.pack(fill="both", expand=True)
        self.points_canvas = tk.Canvas(list_frame, width=300, height=270, highlightthickness=0)
        points_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.points_canvas.yview)
        self.points_rows = ttk.Frame(self.points_canvas)
        self.points_window = self.points_canvas.create_window((0, 0), window=self.points_rows, anchor="nw")
        self.points_canvas.configure(yscrollcommand=points_scroll.set)
        self.points_canvas.pack(side="left", fill="both", expand=True)
        points_scroll.pack(side="right", fill="y")
        self.points_rows.bind("<Configure>", lambda _e: self.points_canvas.configure(scrollregion=self.points_canvas.bbox("all")))
        self.points_canvas.bind("<Configure>", lambda e: self.points_canvas.itemconfigure(self.points_window, width=e.width))
        self.points_canvas.bind("<MouseWheel>", self._scroll_points)

        buttons = ttk.Frame(side)
        buttons.pack(fill="x", pady=(6, 0))
        self.execute_button = ttk.Button(buttons, text="EXECUTAR SEQUÊNCIA XY + CICLO Z", command=self.execute, state="disabled")
        self.execute_button.pack(fill="x", pady=2)
        self.stop_button = ttk.Button(buttons, text="PARAR SEQUÊNCIA", command=self.stop, state="disabled")
        self.stop_button.pack(fill="x", pady=2)
        self.origin_button = ttk.Button(buttons, text="Zerar origem manual X/Y", command=self.set_origin)
        self.origin_button.pack(fill="x", pady=2)
        ttk.Button(buttons, text="Limpar pontos", command=self.clear).pack(fill="x", pady=2)
        ttk.Label(side, text="X+ direita | Y+ frente\nZ executa o ciclo automático da Análise\nClique esquerdo: adicionar / selecionar\nClique direito: apagar selecionado", font=("Segoe UI", 8)).pack(pady=(6, 0))

        self._geometry_changed()

    def _resize_page(self, event):
        self.page_canvas.itemconfigure(self.page_window, width=event.width)

    def _scroll_page(self, event):
        try:
            widget = event.widget
            if widget == self.points_canvas or str(widget).startswith(str(self.points_canvas)):
                return
            if widget == self.canvas or str(widget).startswith(str(self.canvas)):
                return
            self.page_canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass

    @property
    def size_mm(self) -> float:
        try:
            value = float(self.size_var.get().replace(",", "."))
            if value <= 0:
                raise ValueError
            return value
        except ValueError:
            return self.DEFAULT_SIZE_MM

    def _geometry_changed(self):
        value = self.size_mm
        self.size_var.set(f"{value:.3f}")
        self.geometry_info.configure(text=f"Centro: X = 0 / Y = 0  |  Tamanho: {value:.3f} mm")
        self._refresh_rows()
        self._draw()

    def _zoom_changed(self, _value=None):
        zoom = max(0.75, min(8.0, float(self.zoom_var.get())))
        self.zoom_value_label.configure(text=f"{zoom:.2f}×")
        self._draw()

    def _content_geometry(self):
        zoom = max(0.75, min(8.0, float(self.zoom_var.get())))
        sample_px = self.base_sample_px * zoom
        viewport_w = max(self.canvas.winfo_width(), 320)
        viewport_h = max(self.canvas.winfo_height(), 320)
        content_w = max(viewport_w + 160, sample_px + 2 * self.margin + 160)
        content_h = max(viewport_h + 160, sample_px + 2 * self.margin + 160)
        cx, cy = content_w / 2, content_h / 2
        radius_px = sample_px / 2
        scale = sample_px / self.size_mm
        return content_w, content_h, cx, cy, radius_px, scale

    def _geometry(self):
        return self._content_geometry()[2:]

    def _mm_to_px(self, x, y):
        cx, cy, _, scale = self._geometry()
        return cx + x * scale, cy - y * scale

    def _px_to_mm(self, px, py):
        cx, cy, _, scale = self._geometry()
        return (px - cx) / scale, (cy - py) / scale

    def _canvas_point(self, event):
        """Converte coordenada do mouse (viewport) em coordenada do canvas.

        canvasx/canvasy são essenciais quando há zoom e barras de rolagem;
        event.x/event.y sozinhos ficam relativos à janela visível e causam
        exatamente o desalinhamento entre o cursor e o ponto.
        """
        return self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)

    def _inside_sample(self, x, y):
        half = self._half_size_mm()
        if self.shape_var.get() == "Círculo":
            return math.hypot(x, y) <= half
        return abs(x) <= half and abs(y) <= half

    def _half_size_mm(self):
        return self.size_mm / 2.0

    def _point_at(self, px, py):
        for index, point in reversed(list(enumerate(self.points))):
            point_x, point_y = self._mm_to_px(point["x"], point["y"])
            if math.hypot(px - point_x, py - point_y) <= 9:
                return index
        return None

    def _on_left_click(self, event):
        px, py = self._canvas_point(event)
        existing = self._point_at(px, py)
        if existing is not None:
            self.selected_index = existing
            self._refresh_rows()
            self._draw()
            return
        x, y = self._px_to_mm(px, py)
        if not self._inside_sample(x, y):
            return
        self.points.append({"x": x, "y": y, "dwell": 1.0})
        self.selected_index = len(self.points) - 1
        self._refresh_rows()
        self._draw()

    def _on_right_click(self, event):
        px, py = self._canvas_point(event)
        index = self._point_at(px, py)
        if index is None:
            index = self.selected_index
        if index is None or not (0 <= index < len(self.points)):
            return
        self._delete_index(index)

    def _delete_index(self, index):
        del self.points[index]
        if not self.points:
            self.selected_index = None
        else:
            self.selected_index = min(index, len(self.points) - 1)
        self._refresh_rows()
        self._draw()

    def _select(self, index):
        self.selected_index = index
        self._refresh_rows()
        self._draw()

    def _save_row(self, index, x_var, y_var, dwell_var):
        try:
            x = float(x_var.get().replace(",", "."))
            y = float(y_var.get().replace(",", "."))
            dwell = float(dwell_var.get().replace(",", "."))
            if not all(math.isfinite(value) for value in (x, y, dwell)) or dwell < 0:
                raise ValueError
        except ValueError:
            self._refresh_rows()
            return
        if not self._inside_sample(x, y):
            self._refresh_rows()
            return
        self.points[index] = {"x": x, "y": y, "dwell": dwell}
        self.selected_index = index
        self._refresh_rows()
        self._draw()

    def _refresh_rows(self):
        if not hasattr(self, "points_rows"):
            return
        for child in self.points_rows.winfo_children():
            child.destroy()
        for index, point in enumerate(self.points):
            row = tk.Frame(self.points_rows, bd=1, relief="solid")
            row.pack(fill="x", pady=1)
            row.bind("<Button-1>", lambda _e, i=index: self._select(i))
            marker = "●" if self.selected_index == index else "○"
            tk.Button(row, text=marker, width=2, relief="flat", command=lambda i=index: self._select(i)).pack(side="left")
            tk.Label(row, text=f"P{index + 1}", width=3, anchor="w").pack(side="left")
            x_var = tk.StringVar(value=f"{point['x']:.3f}")
            y_var = tk.StringVar(value=f"{point['y']:.3f}")
            dwell_var = tk.StringVar(value=f"{point.get('dwell', 1.0):.2f}")
            for variable in (x_var, y_var, dwell_var):
                tk.Entry(row, textvariable=variable, width=7, justify="center").pack(side="left", padx=1)
            tk.Button(row, text="✓", width=2, relief="flat", command=lambda i=index, xv=x_var, yv=y_var, dv=dwell_var: self._save_row(i, xv, yv, dv)).pack(side="left", padx=1)
            tk.Button(row, text="🗑", width=2, relief="flat", command=lambda i=index: self._delete_index(i)).pack(side="left", padx=1)
        self.count_var.set(f"{len(self.points)} ponto{'s' if len(self.points) != 1 else ''}")
        if hasattr(self, "execute_button") and not self.running:
            self.execute_button.configure(state="normal" if self.points else "disabled")

    def _scroll_points(self, event):
        self.points_canvas.yview_scroll(int(-event.delta / 120), "units")

    def clear(self):
        if self.running:
            return
        self.points.clear()
        self.selected_index = None
        self._refresh_rows()
        self._draw()

    def execute(self):
        if self.running or not self.points or self.on_execute is None:
            return
        self.on_execute([dict(point) for point in self.points])

    def stop(self):
        if self.running and self.on_stop is not None:
            self.on_stop()

    def set_origin(self):
        if not self.running and self.on_set_origin is not None:
            self.on_set_origin()

    def set_running(self, running):
        self.running = bool(running)
        self.execute_button.configure(state="disabled" if self.running or not self.points else "normal")
        self.stop_button.configure(state="normal" if self.running else "disabled")
        self.origin_button.configure(state="disabled" if self.running else "normal")

    def _draw(self):
        if not hasattr(self, "canvas"):
            return
        colors = self.colors_getter()
        content_w, content_h, cx, cy, radius_px, _ = self._content_geometry()
        self.canvas.configure(bg=colors["field"], highlightbackground=colors["border"], scrollregion=(0, 0, content_w, content_h))
        self.canvas.delete("all")
        if self.shape_var.get() == "Círculo":
            self.canvas.create_oval(cx - radius_px, cy - radius_px, cx + radius_px, cy + radius_px, fill=colors["panel"], outline=colors["accent"], width=2)
        else:
            self.canvas.create_rectangle(cx - radius_px, cy - radius_px, cx + radius_px, cy + radius_px, fill=colors["panel"], outline=colors["accent"], width=2)
        self.canvas.create_line(cx - radius_px - self.margin, cy, cx + radius_px + self.margin, cy, fill=colors["border"], width=1)
        self.canvas.create_line(cx, cy - radius_px - self.margin, cx, cy + radius_px + self.margin, fill=colors["border"], width=1)
        self.canvas.create_text(cx + radius_px + 15, cy, text="+X", fill=colors["text"], font=("Segoe UI", 9, "bold"))
        self.canvas.create_text(cx, cy - radius_px - 15, text="+Y", fill=colors["text"], font=("Segoe UI", 9, "bold"))
        self.canvas.create_text(cx + 14, cy + 12, text="0,0", fill=colors["text"], font=("Consolas", 8))
        for i, point in enumerate(self.points, 1):
            px, py = self._mm_to_px(point["x"], point["y"])
            selected = self.selected_index == i - 1
            r = 7 if selected else 5
            self.canvas.create_oval(px - r, py - r, px + r, py + r, fill=colors["danger"], outline=colors["text"] if selected else colors["danger"], width=2 if selected else 1)
            self.canvas.create_text(px + 10, py - 10, text=str(i), fill=colors["text"], font=("Segoe UI", 9, "bold"))

    def update_limits(self, states):
        """Atualiza os seis indicadores sem enviar comandos aos motores."""
        self.current_limit_states = {
            key: states.get(key)
            for key in self.limit_indicators
        }
        colors = self.colors_getter()
        titles = {
            "X_PLUS": "X+ · D9",
            "X_MINUS": "X− · A0",
            "Y_PLUS": "Y+ · D10",
            "Y_MINUS": "Y− · A1",
            "Z_PLUS": "Z+ · D11",
            "Z_MINUS": "Z− · A2",
        }
        for key, widget in self.limit_indicators.items():
            state = states.get(key)
            if state is True:
                status = "ACIONADO"
                background, foreground = colors["danger"], "white"
            elif state is False:
                status = "LIVRE"
                background, foreground = colors["field"], colors["text"]
            else:
                status = "DESCONHECIDO"
                background, foreground = colors["panel"], colors["border"]
            widget.configure(
                text=f"{titles[key]}: {status}",
                bg=background,
                fg=foreground,
            )

    def refresh_theme(self):
        self._draw()
        if hasattr(self, "limit_indicators"):
            self.update_limits(self.current_limit_states)

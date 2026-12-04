"""MiniDict 截图取词链路：从 app.py 纯搬移出的 SnipMixin。

方法体与原 app.py 保持一致，仅将所需 import 作用域调整到本模块。
"""
import os
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from minidict import ui as _ui
from minidict.dictlib import HAS_CJK

# 截图整句模式：虚词淡化（不作为自动主查询，但仍可点击查词）
STOPWORDS = {
    "i", "me", "my", "we", "us", "our", "you", "your", "he", "him", "his",
    "she", "her", "it", "its", "they", "them", "their", "a", "an", "the",
    "and", "or", "but", "so", "if", "of", "to", "in", "on", "at", "by",
    "for", "with", "from", "is", "am", "are", "was", "were", "be", "been",
    "being", "do", "does", "did", "that", "this", "these", "those", "there",
}


class SnipMixin:
    # ---------- 截图取词（借鉴欧路 SnipCapture，OCR 用开源 RapidOCR 离线识别） ----------

    def _snip_capture(self):
        """入口：全屏遮罩选区 -> 抓图 -> 离线 OCR -> 进查词管线。
        截图前隐藏主窗（对标欧路 DICT/HideMainWindowOnSnipCapture），防止截到词典自身。"""
        from minidict import ocr as ocrmod
        from minidict import sniplog
        # 重入保护：从入口起覆盖「请求→遮罩→选区→OCR→回填」全链路。
        # 绝不 withdraw 主窗——否则用户会看到「程序消失」，且 sniplog.begin()
        # 会把在飞的 run 顶成悬空 run。
        if getattr(self, "_snip_inflight", 0) > 0:
            sniplog.log("capture_ignored", reason="ocr in flight",
                        inflight=self._snip_inflight)
            self.msg.config(text="正在识别，请稍候…", foreground=_ui.ACCENT_ORANGE)
            return
        # 先占住 in-flight 再 withdraw：期间 update()/事件循环处理 pending 的 F4 也不会重入
        self._snip_inflight = 1
        self._snip_run = sniplog.begin()
        sniplog.log("capture_enter", mainwin_visible=self.root.state() != "withdrawn")
        self._pre_snip_visible = self.root.state() != "withdrawn"
        self.root.withdraw()
        self.root.update()
        t0 = time.perf_counter()
        ok = ocrmod.ensure_runtime()
        sniplog.log("runtime", ok=ok, first_load=f"{time.perf_counter() - t0:.3f}s")
        if not ok:
            sniplog.end("runtime unavailable")
            self._snip_inflight = 0
            self._restore_after_snip()
            self.msg.config(
                text="OCR 运行库不可用：需 Windows Python 3.11–3.13，或 pip install rapidocr-onnxruntime pillow",
                foreground=_ui.DANGER)
            return
        self.msg.config(text="拖拽框选要识别的区域，Esc 取消", foreground=_ui.ACCENT_ORANGE)
        # 先拍全屏快照：遮罩显示"冻结的屏幕"而非黑底（对标主流截图工具）
        try:
            self._snip_screen_img = ocrmod.grab_screen(None)
            _size = getattr(self._snip_screen_img, "size", None)
            sniplog.log("snapshot_ok",
                        size=f"{_size[0]}x{_size[1]}" if _size
                        else repr(self._snip_screen_img))
        except Exception as e:
            self._snip_screen_img = None
            sniplog.error("snapshot_fail", exc=e)
            sniplog.end("snapshot fail")
            self._snip_inflight = 0
            self._restore_after_snip()
            self.msg.config(text="全屏快照失败，请重试", foreground=_ui.DANGER)
            return
        self._snip_overlay()

    @staticmethod
    def _virtual_screen():
        """整个虚拟桌面（多显示器）的几何：(x, y, w, h)。Windows 用 GetSystemMetrics，
        其他平台退回主屏。快照（ImageGrab all_screens=True）与该区域一一对应。"""
        if sys.platform == "win32":
            try:
                import ctypes
                u = ctypes.windll.user32
                x, y = u.GetSystemMetrics(76), u.GetSystemMetrics(77)   # SM_X/YPVIRTUALSCREEN
                w, h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)   # SM_CX/CYVIRTUALSCREEN
                if w > 0 and h > 0:
                    return x, y, w, h
            except Exception:
                pass
        return 0, 0, 0, 0

    def _snip_overlay(self):
        from minidict import sniplog
        vx, vy, vw, vh = self._virtual_screen()
        if vw <= 0 or vh <= 0:
            vx, vy = 0, 0
            vw, vh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # DPI 缩放：1 英寸对应的像素数 / 96（100% 缩放时 = 1.0）
        try:
            dpi_scale = round(self.root.winfo_fpixels("1i") / 96, 3)
        except Exception:
            dpi_scale = 1.0
        sniplog.log("overlay", virtual=f"({vx},{vy}) {vw}x{vh}", dpi_scale=dpi_scale)
        ov = tk.Toplevel(self.root)
        ov.wm_overrideredirect(True)
        ov.wm_geometry(f"{vw}x{vh}+{vx}+{vy}")   # 覆盖全部显示器（负坐标也能铺到左侧屏）
        cv = tk.Canvas(ov, bg="black", cursor="crosshair", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        state = {"x0": 0, "y0": 0, "rect": None}
        # 背景：全屏快照（PIL Image，覆盖虚拟桌面）；抓图失败则退化为半透明遮罩
        img = getattr(self, "_snip_screen_img", None)
        bg_ok = False
        if img is not None and hasattr(img, "resize"):
            try:
                from PIL import Image, ImageTk   # Image: LANCZOS 常量所在模块
                # LANCZOS 高质量降采样：默认 BICUBIC 缩 1.5x 后文字边缘发糊，
                # 配合 Windows 回拉伸整体观感"变模糊"；LANCZOS 明显更锐
                # （7680x2160 -> 5120x1440 实测 0.22s，不构成卡顿）
                state["bg"] = ImageTk.PhotoImage(
                    img.resize((vw, vh), Image.LANCZOS))  # 引用防 GC
                cv.create_image(0, 0, image=state["bg"], anchor="nw")
                bg_ok = True
            except Exception:
                pass
        if not bg_ok:
            # 背景图生成失败绝不能留死黑屏：降级半透明遮罩（Esc 已在下方绑定）
            self._snip_screen_img = None
            try:
                ov.attributes("-alpha", 0.35)
            except Exception:
                pass
        # 提示条（深色衬底保证任意背景下可读）
        cv.create_rectangle(vw // 2 - 230, 24, vw // 2 + 230, 58,
                            fill="#000000", outline="", stipple="gray50")
        cv.create_text(vw // 2, 41, text="拖拽框选要识别的区域（Esc 取消）",
                       fill=_ui.BG_WHITE, font=(_ui.FONT_FAMILY, 14))
        ov.lift()
        ov.focus_force()
        ov.grab_set()
        cv.focus_set()

        def on_press(e):
            state["x0"], state["y0"] = e.x, e.y
            state["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#ff3333", width=2)

        def on_move(e):
            if state["rect"] is not None:
                cv.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def finish(x1, y1, x2, y2):
            ov.destroy()
            self.root.unbind_all("<Escape>")
            bbox = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            sniplog.log("select", canvas_bbox=bbox)
            if bbox[2] - bbox[0] < 4 or bbox[3] - bbox[1] < 4:
                self._snip_too_small()
                return
            img = getattr(self, "_snip_screen_img", None)
            if img is not None and hasattr(img, "crop"):
                # 画布坐标 -> 快照坐标：快照覆盖整个虚拟桌面，线性映射（兼容高 DPI 与多屏）
                sx = img.width / vw
                sy = img.height / vh
                crop_box = (int(bbox[0] * sx), int(bbox[1] * sy),
                            int(bbox[2] * sx), int(bbox[3] * sy))
                sniplog.log("crop_from_snapshot",
                            scale=f"sx={sx:.4f},sy={sy:.4f}", crop_box=crop_box)
                crop = img.crop(crop_box)
                self._snip_screen_img = None
                bbox_screen = (bbox[0] + vx, bbox[1] + vy, bbox[2] + vx, bbox[3] + vy)
                sniplog.log("ocr_scheduled", screen_bbox=bbox_screen, delay_ms=100)
                self.root.after(100, lambda: self._snip_ocr(bbox_screen, crop))
            else:
                bbox_screen = (bbox[0] + vx, bbox[1] + vy, bbox[2] + vx, bbox[3] + vy)
                sniplog.log("regrab_scheduled", screen_bbox=bbox_screen, delay_ms=150,
                            reason="no snapshot, re-grab after overlay closes")
                self.root.after(150, lambda: self._snip_ocr(bbox_screen))  # 等遮罩消失再抓屏

        cv.bind("<ButtonPress-1>", on_press)
        cv.bind("<B1-Motion>", on_move)
        cv.bind("<ButtonRelease-1>", lambda e: finish(state["x0"], state["y0"], e.x, e.y))

        def _cancel(e=None):
            ov.destroy()
            self.root.unbind_all("<Escape>")
            self._snip_screen_img = None
            self._snip_inflight = 0
            sniplog.end("cancelled")
            self._restore_after_snip()
            self.msg.config(text="", foreground=_ui.INK_MUTED)
        # bind_all：无论焦点在哪（含遮罩外的窗口），Esc 都能取消遮罩
        self.root.bind_all("<Escape>", _cancel, add="+")
        ov.bind("<Escape>", _cancel)

    def _snip_too_small(self):
        """选区过小（<4px，多为误触/单击）的收尾：与 Esc 取消同语义——
        清理状态并恢复主窗。此前漏掉恢复步骤，主窗保持隐藏，用户会
        误以为程序退出了。"""
        from minidict import sniplog
        sniplog.end("selection too small")
        self._snip_screen_img = None
        self._snip_inflight = 0
        self._restore_after_snip()
        self.msg.config(text="", foreground=_ui.INK_MUTED)

    def _snip_ocr(self, bbox, img=None):
        """异步入口（签名不变，遮罩层 finish 回调依赖它）。

        UI 线程只画 busy 浮窗 + 启动 worker，然后立刻返回；
        grab_screen/ocr_text 全在后台线程跑，主线程 _snip_poll 轮询回填。
        seq 序号保证连续触发时旧结果丢弃，不覆盖新查询。"""
        from minidict import ocr as ocrmod
        from minidict import sniplog
        sniplog.log("ocr_begin", has_prefetched=img is not None)
        busy = None
        if bbox:
            # 识别期间的「正在识别…」浮窗（贴选区中心），避免空白假死
            try:
                busy = tk.Toplevel(self.root)
                busy.wm_overrideredirect(True)
                try:
                    busy.attributes("-topmost", True)
                except Exception:
                    pass
                tk.Label(busy, text="正在识别…", bg=_ui.BG_WHITE, fg=_ui.INK_MUTED,
                         font=("Segoe UI", 12), padx=14, pady=8,
                         relief="solid", bd=1).pack()
                busy.wm_geometry(f"+{(bbox[0] + bbox[2]) // 2 - 55}"
                                 f"+{(bbox[1] + bbox[3]) // 2 - 20}")
                busy.update_idletasks()   # 只刷空闲绘制，不处理 pending 的 F4 等事件
            except Exception:
                busy = None
        self._snip_seq = getattr(self, "_snip_seq", 0) + 1
        seq = self._snip_seq
        # 线程安全：worker 只 append 普通 list（GIL 原子），零 Tk 接触；
        # 不在 worker 里调 root.after——非主线程向 Tcl 注册回调会 RuntimeError。
        self._snip_results = getattr(self, "_snip_results", [])
        # 幂等置位：入口 _snip_capture 已置 1，这里只保证直调场景也有在飞标记，绝不再 +1
        self._snip_inflight = max(1, getattr(self, "_snip_inflight", 0))
        if not getattr(self, "_snip_polling", False):
            self._snip_polling = True
            self.root.after(60, self._snip_poll)

        def _worker():
            try:
                shot = img if img is not None else ocrmod.grab_screen(bbox)
                text = ocrmod.ocr_text(shot)
                err = None
            except Exception as e:
                sniplog.error("ocr_fail", exc=e)   # 纯文本写入，允许在 worker
                text, err = None, e
            self._snip_results.append((seq, bbox, text, err, busy))

        threading.Thread(target=_worker, daemon=True).start()

    def _snip_poll(self):
        """主线程轮询：取后台 OCR 结果逐个回填；还有在飞的继续排下一拍。"""
        results = getattr(self, "_snip_results", [])
        self._snip_results = []
        for item in results:
            self._snip_finish(*item)
        if getattr(self, "_snip_inflight", 0) > 0:
            self.root.after(60, self._snip_poll)
        else:
            self._snip_polling = False

    def _snip_finish(self, seq, bbox, text, err, busy):
        """OCR 结果回填（主线程执行）：busy 必销毁，过期结果丢弃，其余沿用原业务。"""
        from minidict import sniplog
        if busy is not None:
            try:
                if busy.winfo_exists():
                    busy.destroy()
            except Exception:
                pass
        # 唯一的结果侧清零点：异常/无文本/过期/成功都先销毁 busy 再减 1
        self._snip_inflight = max(0, getattr(self, "_snip_inflight", 1) - 1)
        if seq != getattr(self, "_snip_seq", 0):
            sniplog.log("ocr_stale", seq=seq, current=getattr(self, "_snip_seq", 0))
            return
        if err is not None:
            sniplog.end("ocr error")
            self._restore_after_snip()
            self.msg.config(text=f"识别失败：{err}", foreground=_ui.DANGER)
            return
        if not text:
            sniplog.end("no text")
            self._restore_after_snip()
            self.msg.config(text="未识别出文字", foreground=_ui.DANGER)
            return
        # 英文整句（≥3 词）走句子模式：词组优先 + 逐词可点；单词/短语直查首词
        tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
        # 粘连串兜底：OCR 漏空格时整行只有一个 token，用可选 symspellpy 补空格。
        # CJK 与正常文本不走此路径；缺库时等价现状。
        segmented = False
        if len(tokens) <= 1 and not HAS_CJK.search(text) and re.search(r"[A-Za-z]{16,}", text):
            try:
                from minidict import lemma
                parts = lemma.segment(text)
            except Exception:
                parts = []
            if len(parts) >= 2:
                tokens = parts
                segmented = True
        if HAS_CJK.search(text):
            mode = "cjk"
            query = text
        elif len(tokens) >= 3:
            mode = "sentence"
            query = ""
        else:
            mode = "word"
            query = tokens[0] if tokens else ""
        sniplog.log("decision", mode=mode, n_tokens=len(tokens), tokens=tokens,
                    query=query, raw=text, **({"segmented": True} if segmented else {}))
        if mode == "sentence":
            sniplog.end("sentence view")
            self._restore_after_snip()
            self.msg.config(text=f"识别到句子：{text[:40]}", foreground=_ui.INK_MUTED)
            self._qlog_source = "snip"
            self._show_sentence(text, tokens)
            self._snip_popup(bbox, text, tokens)
            return
        if not query:
            sniplog.end("no token")
            self._restore_after_snip()
            self.msg.config(text=f"识别到：{text[:40]}", foreground=_ui.INK_MUTED)
            return
        self.msg.config(text=f"识别到：{text[:40]}", foreground=_ui.INK_MUTED)
        # 输入框完整回填识别原文；查询对象仍是首词（单词/短语模式）
        self.var.set(text)
        self._qlog_source = "snip"
        self._render_results(query, record=True)
        self._restore_after_snip()
        sniplog.end("done")
        # 取词弹窗：框选位置原地显示识别原文 + 各词中文释义（对标欧路 CaptureGrabWnd::nativeShow）
        self._snip_popup(bbox, text, tokens)

    def _snip_popup(self, bbox, text: str, tokens: list[str]):
        """在框选位置附近弹出取词结果小窗：原文+复制+逐词中文释义。"""
        # 收集各词释义（多单词逐个查，去重、上限 6 个）
        rows: list[tuple[str, str]] = []
        if HAS_CJK.search(text):
            for d in self._active_dicts():
                zh = getattr(d, "search_zh", None)
                if zh is None:
                    continue
                for w, seg in zh(text, 4):
                    if w.lower() not in [r[0].lower() for r in rows]:
                        rows.append((w, seg[:80]))
                if rows:
                    break
        else:
            seen: set[str] = set()
            # 词组优先：n-gram 命中的词组（feel like 等）整行置顶，语义比拆词准确
            phrase = self._phrase_query(tokens)
            if phrase:
                for d in self._active_dicts():
                    if getattr(d, "_mgr", None) is not None:
                        continue
                    ents = self._phrase_entries(d, phrase)
                    if ents:
                        rows.append((f"{phrase} 〔词组〕",
                                     self._plain_zh(ents[0].definition)))
                        break
                seen.update(w.casefold() for w in phrase.split())
            for w in tokens:
                if len(rows) >= 5:
                    break
                key = w.casefold()
                if key in seen or w.lower() in STOPWORDS:
                    continue
                seen.add(key)
                hit = self._lookup_zh(w)
                if hit:
                    rows.append(hit)

        pop = tk.Toplevel(self.root)
        pop.wm_overrideredirect(True)
        pop.configure(background=_ui.BG_WHITE)
        try:
            pop.attributes("-topmost", True)
        except Exception:
            pass
        frm = tk.Frame(pop, bg=_ui.BG_WHITE, padx=10, pady=8)
        frm.pack(fill="both", expand=True)

        # 顶部：识别原文 + 复制按钮
        head = tk.Frame(frm, bg=_ui.BG_WHITE)
        head.pack(fill="x")
        tk.Label(head, text="📷 ", bg=_ui.BG_WHITE).pack(side="left")
        raw = text if len(text) <= 48 else text[:48] + "…"
        tk.Label(head, text=raw, bg=_ui.BG_WHITE, fg=_ui.INK_SOFT,
                 font=("Segoe UI", 11, "bold"), wraplength=380, justify="left"
                 ).pack(side="left", fill="x", expand=True)

        def copy_text():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            copy_btn.configure(text="✓ 已复制", foreground=_ui.ACCENT_GREEN)
            pop.after(1200, lambda: (copy_btn.configure(text="复制原文",
                                                     foreground=_ui.ACCENT), None))

        copy_btn = tk.Button(head, text="复制原文", command=copy_text,
                             relief="flat", bg=_ui.SEL_BLUE, fg=_ui.ACCENT,
                             font=("Segoe UI", 9), cursor="hand2")
        copy_btn.pack(side="right", padx=(6, 0))

        # 逐词释义
        for w, zh in rows[:6]:
            line = tk.Frame(frm, bg=_ui.BG_WHITE)
            line.pack(fill="x", pady=(5, 0))
            tk.Label(line, text=w, bg=_ui.BG_WHITE, fg=_ui.ACCENT,
                     font=("Segoe UI", 13, "bold")).pack(side="left")
            tk.Label(line, text=zh, bg=_ui.BG_WHITE, fg="#444444",
                     font=("Microsoft YaHei", 11), wraplength=340,
                     justify="left", anchor="w").pack(side="left", fill="x",
                                                      expand=True, padx=(8, 0))

        # 底部操作
        foot = tk.Frame(frm, bg=_ui.BG_WHITE)
        foot.pack(fill="x", pady=(8, 0))

        def open_main():
            close()
            self._show_main()
            self._qlog_source = "click"
            self._do_search()

        tk.Button(foot, text="主窗查看完整释义", command=open_main, relief="flat",
                  bg=_ui.SEL_BLUE, fg=_ui.ACCENT, font=(_ui.FONT_FAMILY, 9),
                  cursor="hand2").pack(side="left")
        tk.Label(foot, text="Esc 关闭", bg=_ui.BG_WHITE, fg="#999999",
                 font=("Segoe UI", 9)).pack(side="right")

        # 定位：框选区域下方；放不下则上方；按选区所在屏幕钳制在屏内
        # （选区在主屏 → 钳到主屏；在副屏 → 钳到整个虚拟屏，
        #   避免双屏下弹窗被拉离副屏选区或伸出虚拟屏外）
        vx, vy, vw, vh = self._virtual_screen()
        mw = self.root.winfo_screenwidth()
        mh = self.root.winfo_screenheight()
        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
        if 0 <= cx < mw and 0 <= cy < mh:      # 主屏选区
            bx, by, bw, bh = 0, 0, mw, mh
        else:                                   # 副屏选区
            bx, by, bw, bh = vx, vy, vw, vh
        x = max(bx + 4, min(bbox[0], bx + bw - pw - 4))
        y = bbox[3] + 8
        if y + ph > by + bh - 4:
            y = max(by + 4, bbox[1] - ph - 8)
        pop.wm_geometry(f"+{x}+{y}")
        pop.deiconify()

        def close(*_a):
            if pop.winfo_exists():
                try:
                    pop.grab_release()
                except Exception:
                    pass
                pop.destroy()
                try:
                    self.root.unbind_all("<Escape-popup>")
                except Exception:
                    pass

        # Esc 关闭（绑定到 popup 与全局），点击主窗等其他位置（失焦）自动关闭，15s 超时兜底
        pop.bind("<Escape>", close)
        try:
            self.root.bind_all("<Escape-popup>", close)
        except Exception:
            pass
        pop.bind("<FocusOut>", lambda e: pop.after(200, close))
        pop.after(15000, close)
        try:
            pop.grab_set()
            pop.focus_force()
        except Exception:
            pass
        return pop

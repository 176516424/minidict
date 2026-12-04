# -*- coding: utf-8 -*-
"""划词查词（select）测试。

确定性策略：SendInput 只投递到系统前台窗口，自动化测试抢不到前台
（Windows 前台锁），因此不真实发键；改为直接注入剪贴板状态驱动
_select_poll 状态机 + 直调 _select_use_text 验证查词管线。
send_ctrl_c 只断言 INPUT 结构正确（sizeof==40 on x64），不真发按键。

零第三方依赖；需要带 tkinter 的 Python（Windows 用 C:\\Python312\\python.exe）。
"""

from _test_bootstrap import configure_console
configure_console()
import ctypes
import os
import sys
import time
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict import hotkeys as hkmod

PASS = 0
FAIL = 0


def check(name, actual, expect):
    global PASS, FAIL
    ok = actual == expect
    PASS += ok
    FAIL += not ok
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"-> {actual!r} (want {expect!r})")


def check_true(name, cond):
    check(name, bool(cond), True)


# ---------- 1. 热键配置 ----------

check("默认配置 select=Ctrl+Alt+D", hkmod.DEFAULT_CONFIG.get("select"), "Ctrl+Alt+D")
check("ACTION_NAMES 含划词中文名", hkmod.ACTION_NAMES.get("select"), "划词查词")
actions = [b[0] for b in hkmod.build_bindings(hkmod.DEFAULT_CONFIG)]
check_true("默认绑定含 select", "select" in actions)
check_true("snip 仍是默认绑定第 1 项", actions and actions[0] == "snip")
check_true("show 仍是默认绑定第 2 项", len(actions) > 1 and actions[1] == "show")
check("tk_sequences Ctrl+Alt+D", hkmod.tk_sequences("Ctrl+Alt+D"),
      ["<Control-Alt-d>", "<Control-Alt-D>"])

# ---------- 2. send_ctrl_c 结构正确性（不真发按键） ----------

from minidict import select as selmod

check_true("send_ctrl_c 在 win32 可导入", hasattr(selmod, "send_ctrl_c"))
check("INPUT_SIZE 与平台规格一致",
      selmod.INPUT_SIZE,
      40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
if hasattr(selmod, "_win_input_structs"):
    _I, _K = selmod._win_input_structs()
    check("真实 INPUT 结构字节数 == SendInput 规格",
          ctypes.sizeof(_I), selmod.INPUT_SIZE)
check_true("mods_held 可导入", hasattr(selmod, "mods_held"))
if sys.platform == "win32":
    seq0 = selmod.clipboard_seq()
    # GetClipboardSequenceNumber 在空剪贴板/非交互 CI session 中可合法返回 0；
    # 封装在 API 不可用时也按约定返回 None。后续 GUI 用例覆盖序列号变化路径。
    check_true("clipboard_seq 返回非负整数或 None",
               seq0 is None or (isinstance(seq0, int) and seq0 >= 0))

# ---------- 2b. 气泡定位：虚拟桌面 clamp（双屏场景回归） ----------

vs_dual = (0, 0, 5120, 1440)          # 用户实际环境：双 2560 屏横排
check("副屏鼠标位置不被拉回主屏",
      selmod._popup_pos(3000, 700, 360, 200, vs_dual), (3012, 718))
check("右边缘溢出 clamp 到虚拟桌面右界",
      selmod._popup_pos(5000, 100, 360, 200, vs_dual), (5120 - 360 - 8, 118))
check("下边缘溢出 clamp 到虚拟桌面下界",
      selmod._popup_pos(100, 1400, 360, 200, vs_dual), (112, 1440 - 200 - 8))
check("无鼠标坐标时虚拟桌面居中",
      selmod._popup_pos(None, None, 360, 200, vs_dual),
      ((5120 - 360) // 2, (1440 - 200) // 2))
vs_left = (-2560, 0, 5120, 1440)      # 主屏在左、副屏在负坐标一侧
check("负坐标副屏鼠标位置保持", selmod._popup_pos(-2500, 700, 360, 200, vs_left),
      (-2488, 718))
check_true("win32 下 _virtual_screen 返回正尺寸",
      sys.platform != "win32" or selmod._virtual_screen()[2] > 0)

# ---------- 3. 词/句分流 ----------

from minidict.select import classify

check("单词 -> word", classify("dictionary"), ("word", "dictionary"))
check("双词短语整体查询", classify("on hold"), ("word", "on hold"))
check("三词短语无标点仍为 word", classify("look forward to"),
      ("word", "look forward to"))
check("含句末标点且>=3词 -> sentence",
      classify("I really feel like having a word with you."),
      ("sentence", "I really feel like having a word with you."))
check(">=8词无标点 -> sentence",
      classify("a b c d e f g h"), ("sentence", "a b c d e f g h"))
check("中文无空格整段 word", classify("不方便"), ("word", "不方便"))
check("首尾空白剥离", classify("  running  \n"), ("word", "running"))

# ---------- 4. GUI：轮询状态机 + 查词管线 ----------

has_gui = True
try:
    root_probe = tk.Tk()
    root_probe.destroy()
except tk.TclError:
    has_gui = False
    print("SKIP: 无 GUI 环境，跳过划词管线 e2e")

if has_gui:
    from minidict.app import MiniDictApp

    root = tk.Tk()
    app = MiniDictApp(root)
    root.withdraw()
    root.update()

    def pump(deadline_s, ready):
        end = time.time() + deadline_s
        while time.time() < end:
            root.update()
            if ready():
                return True
            time.sleep(0.02)
        return ready()

    # 4a. 重入保护：inflight 期间直接拒绝（不触发 SendInput）
    app._select_inflight = 1
    app._select_grab()
    check("inflight 期间提示正在划词", app.msg.cget("text"), "正在划词，请稍候…")
    check("inflight 期间不重置标记", app._select_inflight, 1)
    app._select_inflight = 0
    root.update()

    # 4b. 成功路径：注入「目标程序已复制」的剪贴板状态 -> poll 弹气泡 + 恢复
    root.clipboard_clear()
    root.clipboard_append("KEEPME")
    root.update()
    app._select_inflight = 1
    app._select_prev_clip = "KEEPME"
    root.clipboard_clear()
    root.clipboard_append("dictionary")   # 模拟目标程序复制了选中词
    root.update()
    app._select_poll()                    # 直调一次：应命中变化并完成
    check_true("poll 后弹出气泡", getattr(app, "_sel_popup", None) is not None)
    check_true("poll 状态栏划词反馈", app.msg.cget("text").startswith("划词"))
    check_true("poll 后重入标记复位", app._select_inflight == 0)
    check("原剪贴板文本已恢复", app._select_read_clip(), "KEEPME")
    check_true("主窗不被自动填充（点击才进）", app.var.get() != "dictionary")

    # 4c. 查询日志来源（气泡自身记录 select）
    from minidict.querylog import get_log
    recent = get_log().recent(1)
    check_true("查询日志来源 select", recent and recent[0].get("source") == "select",
               ) if recent else check("查询日志来源 select", "empty", "select")

    # 4d. 超时路径：剪贴板无变化 -> 未取到提示 + 剪贴板不被破坏
    app._select_inflight = 1
    app._select_prev_clip = "KEEPME"
    app._select_deadline = 0
    app._select_poll()
    got = pump(6.0, lambda: "未取到" in app.msg.cget("text"))
    check_true("无变化超时提示", "未取到" in app.msg.cget("text"))
    check("超时路径剪贴板保持原样", app._select_read_clip(), "KEEPME")
    check_true("超时后重入标记复位", app._select_inflight == 0)

    # 4e. 非文本剪贴板（clipboard_get 抛错）-> prev=None，不崩
    app._select_inflight = 1
    app._select_prev_clip = None
    app._select_deadline = 0
    root.clipboard_clear()
    app.msg.config(text="")               # 清掉 4d 残留提示，避免 ready 提前命中
    root.update()
    app._select_poll()
    got = pump(6.0, lambda: "未取到" in app.msg.cget("text"))
    check_true("空剪贴板超时不崩", "未取到" in app.msg.cget("text"))
    check_true("空剪贴板路径重入复位", app._select_inflight == 0)

    # 4f. 句视图分流：长句进 _show_sentence（桩替身）
    rec = []
    app._show_sentence = lambda t, tokens: rec.append(t)
    app._select_use_text("I really feel like having a word with you today.")
    check_true("长句分流到句视图", len(rec) == 1 and rec[0].startswith("I really"))
    del app._show_sentence

    # 4g. 词/短语管线：气泡展示；点「⤢ 主窗完整结果」才渲染主窗
    app._popup_close()
    app._select_use_text("on hold")
    check_true("短语弹出气泡", getattr(app, "_sel_popup", None) is not None)
    check_true("气泡未回填主窗输入框", app.var.get() != "on hold")
    app._popup_to_main()
    check("点击后输入框回填", app.var.get(), "on hold")
    got = pump(8.0, lambda: "hold" in app.text.get("1.0", "end").lower())
    check_true("点击后主窗查询结果渲染", "hold" in app.text.get("1.0", "end").lower())

    # 4h. 修饰键按住时延迟发送（真实链路主因回归：Ctrl+Alt+D 松键前发 Ctrl+C
    #     会被目标程序当成 Ctrl+Alt+C / Alt+C 吞掉）
    sent = []
    _real_mods, _real_send, _real_fg = selmod.mods_held, selmod.send_ctrl_c, selmod.foreground_title
    selmod.mods_held = lambda: True
    selmod.foreground_title = lambda: "Notepad"   # 桩：前台不是 MiniDict 自己
    selmod.send_ctrl_c = lambda: sent.append(1) or False   # 桩：不真发键
    app._select_inflight = 0
    app._select_grab()
    pump(0.15, lambda: len(sent) > 0)
    check("修饰键按住时不发送", len(sent), 0)
    check_true("延迟期间保持 inflight", app._select_inflight == 1)
    selmod.mods_held = lambda: False
    pump(1.0, lambda: len(sent) > 0)
    check_true("修饰键松开后发送", len(sent) == 1)
    check_true("桩返回 False 走失败路径", app._select_inflight == 0)

    # 4i. 兜底：修饰键一直按着也不永久等待（600ms 后仍发送）
    selmod.mods_held = lambda: True
    sent.clear()
    app._select_inflight = 0
    app._select_grab()
    pump(2.0, lambda: len(sent) > 0)
    check_true("等待超时兜底发送", len(sent) == 1)
    check_true("兜底后重入复位", app._select_inflight == 0)
    selmod.mods_held, selmod.send_ctrl_c = _real_mods, _real_send
    selmod.foreground_title = _real_fg

    # 4j. 同文本重新复制：文本对比无法区分，靠剪贴板序列号判定
    seq_old = selmod.clipboard_seq()
    root.clipboard_clear()
    root.clipboard_append("dictionary")   # 与 prev 相同的文本，但序列号 +1
    root.update()
    app._select_inflight = 1
    app._select_prev_clip = "dictionary"
    app._select_prev_seq = seq_old
    app._select_deadline = 0
    app._select_poll()
    check("同文本+序列号变化仍取词", getattr(app, "_sel_popup_word", None), "dictionary")
    check_true("同文本路径重入复位", app._select_inflight == 0)

    # 4k. 序列号不变且文本相同：维持超时（未复制）
    root.clipboard_clear()
    root.clipboard_append("KEEPME")
    root.update()
    app._select_inflight = 1
    app._select_prev_clip = "KEEPME"
    app._select_prev_seq = selmod.clipboard_seq()
    app._select_deadline = 0
    app._select_poll()
    got = pump(6.0, lambda: "未取到" in app.msg.cget("text"))
    check_true("同文本无序列号变化仍超时", "未取到" in app.msg.cget("text"))
    check_true("超时路径重入复位", app._select_inflight == 0)

    # 4l. 主窗已在前台按划词键：不模拟 Ctrl+C，退化为唤起主窗
    shown, sent2 = [], []
    _real_show, _real_fg = app._show_main, selmod.foreground_title
    selmod.send_ctrl_c = lambda: sent2.append(1) or False
    app._show_main = lambda: shown.append(1)
    selmod.foreground_title = lambda: root.title()
    app._select_inflight = 0
    app._select_grab()
    check("主窗前台时直接唤起主窗", shown, [1])
    check_true("主窗前台不模拟复制", len(sent2) == 0)
    check_true("主窗前台路径重入复位", app._select_inflight == 0)
    check_true("主窗前台提示引导文案", "前台" in app.msg.cget("text"))
    app._show_main, selmod.foreground_title = _real_show, _real_fg

    # 4m. 词模式 → 气泡弹窗（主窗保持后台）；气泡关闭后引用清空
    app._popup_close()
    root.withdraw()
    root.update()
    app._select_use_text("dictionary")
    check_true("词模式弹出气泡", getattr(app, "_sel_popup", None) is not None)
    check_true("主窗保持后台不抢焦点", root.state() == "withdrawn")
    ptxt = getattr(app, "_sel_popup_text", None)
    check_true("气泡含词头", ptxt is not None and "dictionary" in ptxt.get("1.0", "end"))
    app._popup_close()
    check_true("气泡关闭后引用清空", getattr(app, "_sel_popup", None) is None)

    # 4n. 气泡发音：朗读气泡词（不依赖主窗 current_word），无固定按钮
    app._select_use_text("dictionary")
    pwin = getattr(app, "_sel_popup", None)
    check_true("气泡重新弹出", pwin is not None)
    kids = pwin.winfo_children()
    btns = []
    for k in kids:
        for k2 in k.winfo_children():
            btns.extend(w for w in k2.winfo_children() if isinstance(w, tk.Button))
    texts = [b.cget("text") for b in btns]
    check_true("气泡无固定按钮", all("固定" not in t for t in texts))
    check_true("气泡发音按钮存在", any("发音" in t for t in texts))
    _real_worker, called = app._speak_worker, []
    app._speak_worker = lambda w: called.append(w)   # 桩：不真起 TTS 进程
    app._popup_speak("dictionary")
    check("气泡发音朗读气泡词", called, ["dictionary"])
    app._popup_speak("   ")
    check("空白词不触发发音", called, ["dictionary"])
    app._speak_worker = _real_worker
    app._popup_close()

    root.destroy()

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

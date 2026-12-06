package com.iriscode.s9prores

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.Spinner
import android.widget.TextView
import java.util.concurrent.Executors

/**
 * 路线 A · 安卓原生 USB 3.0 直连 App（v0.2.0）
 *
 * 相比 v0.1.0 的改动：
 *  1. 启动即扫描 USB 总线（可见 OTG / 线材 / DRP 协商到底通没通，不再盲报「无兼容设备」）；
 *  2. USB 权限改为「广播 + 轮询 hasPermission」双保险，兼容 Android 13/14 与国产 ROM 的广播拦截；
 *  3. 声明 singleTop + onNewIntent，接管 USB_DEVICE_ATTACHED 系统自动授权与热插拔；
 *  4. 策略下拉标签与 tools/mlprores.py LEVEL_NAMES 完全对齐（3/4/5 是菜单分流，不是固定 4K）；
 *  5. 新增「速率诊断」：用 Bulk 端点 maxPacketSize(1024/512/64) 反推 USB 3.x / 2.0 / 1.1。
 */
class MainActivity : Activity() {

    companion object {
        private const val ACTION_USB_PERMISSION = "com.iriscode.s9prores.USB_PERMISSION"
        private const val PERMISSION_POLL_MS = 300L
        private const val PERMISSION_TIMEOUT_MS = 20_000L

        private val POLICY_LEVELS = intArrayOf(3, 4, 5, 1, 2, 0)
        private val POLICY_LABELS = arrayOf(
            "Level 3 · Split 422：MOV 422/10-L → ProRes 422（推荐）",
            "Level 4 · Split HQ：MOV 422/10-L → ProRes 422 HQ",
            "Level 5 · Split Dual：MOV 420→422 / MOV 422→HQ",
            "Level 1 · 全 MOV 10-bit → ProRes 422",
            "Level 2 · 全 MOV 10-bit → ProRes 422 HQ",
            "Level 0 · 原厂 OFF（不注入）"
        )
    }

    private val exec = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(android.os.Looper.getMainLooper())
    private lateinit var usbManager: UsbManager

    private var pendingCallback: ((Boolean) -> Unit)? = null
    private var serial: CdcAcmSerial? = null
    private var console: ProResConsole? = null

    private lateinit var tvEnv: TextView
    private lateinit var tvUsbState: TextView
    private lateinit var tvSerialState: TextView
    private lateinit var tvDiag: TextView
    private lateinit var tvLog: TextView
    private lateinit var spinnerPolicy: Spinner
    private lateinit var cbEnable4k: CheckBox
    private lateinit var btnUsbConnect: Button
    private lateinit var btnUsbEnable: Button
    private lateinit var btnUsbDisable: Button
    private lateinit var btnSerialConnect: Button
    private lateinit var btnInstall: Button
    private lateinit var btnSwitch: Button
    private lateinit var btnStatus: Button
    private lateinit var btnUninstall: Button
    private lateinit var btnScan: Button
    private lateinit var btnSpeed: Button

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action != ACTION_USB_PERMISSION) return
            val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
            val device = intent.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE)
            val cb = pendingCallback
            pendingCallback = null
            if (cb != null) {
                logLine("USB 权限广播：${if (granted) "已授予" else "被拒绝"}", if (granted) "ok" else "err")
                cb(granted)
            } else if (device != null && granted && usbManager.hasPermission(device)) {
                logLine("收到 USB 自动授权：${"%04X:%04X".format(device.vendorId, device.productId)}", "ok")
            }
        }
    }

    private val hotplugReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> {
                    val d = intent.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE)
                    if (d != null) {
                        logLine("插上设备 ${"%04X:%04X".format(d.vendorId, d.productId)}（${d.deviceName}）", "info")
                    }
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    val d = intent.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE)
                    if (d != null) {
                        logLine("拔出设备 ${"%04X:%04X".format(d.vendorId, d.productId)}", "info")
                    }
                    try { serial?.close() } catch (_: Throwable) {}
                    serial = null
                    console = null
                    ui { tvSerialState.text = "串口：未连接" }
                }
            }
            mainHandler.postDelayed({ scanBus(quiet = true) }, 400)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        usbManager = getSystemService(Context.USB_SERVICE) as UsbManager

        tvEnv = findViewById(R.id.tvEnv)
        tvUsbState = findViewById(R.id.tvUsbState)
        tvSerialState = findViewById(R.id.tvSerialState)
        tvDiag = findViewById(R.id.tvDiag)
        tvLog = findViewById(R.id.tvLog)
        spinnerPolicy = findViewById(R.id.spinnerPolicy)
        cbEnable4k = findViewById(R.id.cbEnable4k)
        btnUsbConnect = findViewById(R.id.btnUsbConnect)
        btnUsbEnable = findViewById(R.id.btnUsbEnable)
        btnUsbDisable = findViewById(R.id.btnUsbDisable)
        btnSerialConnect = findViewById(R.id.btnSerialConnect)
        btnInstall = findViewById(R.id.btnInstall)
        btnSwitch = findViewById(R.id.btnSwitch)
        btnStatus = findViewById(R.id.btnStatus)
        btnUninstall = findViewById(R.id.btnUninstall)
        btnScan = findViewById(R.id.btnScan)
        btnSpeed = findViewById(R.id.btnSpeed)

        val adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, POLICY_LABELS)
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        spinnerPolicy.adapter = adapter
        spinnerPolicy.setSelection(0)
        cbEnable4k.isChecked = true

        val hasHost = packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_USB_HOST)
        tvEnv.text = "机型：${Build.MANUFACTURER} ${Build.MODEL} · Android ${Build.VERSION.RELEASE} (SDK ${Build.VERSION.SDK_INT})\n" +
            "USB Host 声明：${if (hasHost) "是" else "否（系统未声明，安卓手机通常仍有 OTG，按实际枚举为准）"}\n" +
            "服务模式要求：USB 3.x 数据链路（USB 2.0 口 / 充电线会握手失败）"

        registerReceivers()
        bindButtons()

        logLine("v0.2.0 就绪。启动已自动扫描 USB 总线，结果见「USB 总线诊断」。", "info")
        logLine("流程：相机进服务模式 → 插 OTG → 阶段1 下发 9340=1 → 拔插切串口 → 阶段2 注入。", "info")
        scanBus(quiet = true)
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent?.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) {
            val d = intent.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE)
            if (d != null) {
                logLine("系统把设备交给本页：${"%04X:%04X".format(d.vendorId, d.productId)}", "info")
                if (usbManager.hasPermission(d)) {
                    logLine("该设备已自动授权，可直接点「探测设备」。", "ok")
                }
            }
            mainHandler.postDelayed({ scanBus(quiet = true) }, 400)
        }
    }

    private fun registerReceivers() {
        val permFilter = IntentFilter(ACTION_USB_PERMISSION)
        val hotFilter = IntentFilter().apply {
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        if (Build.VERSION.SDK_INT >= 33) {
            try {
                registerReceiver(usbReceiver, permFilter, Context.RECEIVER_NOT_EXPORTED)
            } catch (e: Exception) {
                registerReceiver(usbReceiver, permFilter, Context.RECEIVER_EXPORTED)
            }
            registerReceiver(hotplugReceiver, hotFilter, Context.RECEIVER_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            registerReceiver(usbReceiver, permFilter)
            @Suppress("UnspecifiedRegisterReceiverFlag")
            registerReceiver(hotplugReceiver, hotFilter)
        }
    }

    override fun onDestroy() {
        try { unregisterReceiver(usbReceiver) } catch (_: Exception) {}
        try { unregisterReceiver(hotplugReceiver) } catch (_: Exception) {}
        try { serial?.close() } catch (_: Exception) {}
        exec.shutdown()
        super.onDestroy()
    }

    private fun bindButtons() {
        btnUsbConnect.setOnClickListener { doProbe() }
        btnUsbEnable.setOnClickListener { doEnable9340(true) }
        btnUsbDisable.setOnClickListener { doEnable9340(false) }
        btnSerialConnect.setOnClickListener { doSerialConnect() }
        btnInstall.setOnClickListener { doInstall() }
        btnSwitch.setOnClickListener { doSwitch() }
        btnStatus.setOnClickListener { doStatus() }
        btnUninstall.setOnClickListener { doUninstall() }
        btnScan.setOnClickListener { scanBus(quiet = false) }
        btnSpeed.setOnClickListener { doSpeedDiag() }
    }

    // ---- 通用 ----

    private fun selectedLevel(): Int = POLICY_LEVELS[spinnerPolicy.selectedItemPosition]

    private fun ui(block: () -> Unit) = runOnUiThread(block)

    private fun logLine(msg: String, kind: String) {
        ui {
            tvLog.append(msg + "\n")
            val scroll = tvLog.parent as? android.widget.ScrollView
            scroll?.post { scroll.fullScroll(android.view.View.FOCUS_DOWN) }
        }
    }

    private fun runTask(name: String, block: () -> Unit) {
        exec.execute {
            try {
                block()
            } catch (e: Throwable) {
                logLine("[$name] 失败: ${e.javaClass.simpleName}: ${e.message}", "err")
            }
        }
    }

    // ---- USB 诊断 ----

    private fun scanBus(quiet: Boolean) {
        val r = UsbDiag.scan(usbManager)
        ui { tvDiag.text = r.text }
        if (!quiet) {
            logLine("扫描完成：${r.deviceCount} 个设备，${r.linkSpeed}；服务模式=${if (r.serviceFound) "在" else "无"}，串口=${if (r.serialFound) "在" else "无"}", "info")
        }
    }

    private fun doSpeedDiag() = runTask("速率诊断") {
        val r = UsbDiag.scan(usbManager)
        ui { tvDiag.text = r.text }
        logLine("链路判定：${r.linkSpeed}", if (r.bulkMaxPacket >= 1024) "ok" else "warn")

        if (!r.serviceFound && !r.serialFound) {
            logLine("总线上没有松下目标设备。请确认：相机是否已进服务模式、OTG 开关是否打开、是否用了数据线。", "err")
            return@runTask
        }
        val target = findDevice(S9Config.USB_VID, S9Config.USB_PID) ?: findDevice(S9Config.USB_VID, S9Config.USB_PID_SERIAL)
        if (target == null) return@runTask
        logLine("开始对 ${"%04X:%04X".format(target.vendorId, target.productId)} 做打开/占用测试…", "info")
        requestPermission(target) { granted ->
            if (!granted) { logLine("未获得权限，无法继续打开测试。", "err"); return@requestPermission }
            runTask("打开测试") {
                val conn = usbManager.openDevice(target)
                if (conn == null) {
                    logLine("openDevice 返回 null：系统层拒绝打开（驱动/权限/设备被占用）。", "err")
                    return@runTask
                }
                logLine("openDevice 成功。", "ok")
                val raw = conn.rawDescriptors
                if (raw != null && raw.size >= 12) {
                    val bcdUsb = (raw[2].toInt() and 0xFF) or ((raw[3].toInt() and 0xFF) shl 8)
                    logLine("描述符 bcdUSB=0x${Integer.toHexString(bcdUsb)}（0x0300=USB3.0，0x0200=USB2.0，0x0110=USB1.1）", "info")
                }
                for (i in 0 until target.interfaceCount) {
                    val itf = target.getInterface(i)
                    val ok = conn.claimInterface(itf, true)
                    logLine("claimInterface[$i] class=0x${Integer.toHexString(itf.interfaceClass)} → ${if (ok) "成功" else "失败"}", if (ok) "ok" else "err")
                    if (ok) { try { conn.releaseInterface(itf) } catch (_: Throwable) {} }
                }
                conn.close()
                logLine("打开测试结束（不写相机任何状态）。", "info")
            }
        }
    }

    private fun findDevice(vid: Int, pid: Int): UsbDevice? {
        for (d in usbManager.deviceList.values) {
            if (d.vendorId == vid && d.productId == pid) return d
        }
        return null
    }

    private fun piFlags(): Int {
        var f = PendingIntent.FLAG_UPDATE_CURRENT
        if (Build.VERSION.SDK_INT >= 31) f = f or PendingIntent.FLAG_MUTABLE
        return f
    }

    /**
     * 权限请求：广播 + 轮询双保险。
     * 部分 ROM（ColorOS / OriginOS / HyperOS）与 Android 14 会吞掉 USB 权限广播，
     * 只靠 onReceive 会永久卡住；这里同时用 hasPermission() 轮询兜底。
     */
    private fun requestPermission(device: UsbDevice, cb: (Boolean) -> Unit) {
        if (usbManager.hasPermission(device)) { cb(true); return }
        pendingCallback = cb

        val pi = PendingIntent.getBroadcast(
            this, 0, Intent(ACTION_USB_PERMISSION).setPackage(packageName), piFlags()
        )
        usbManager.requestPermission(device, pi)
        logLine("已请求 USB 权限，请在系统弹窗点「允许」（同时开启轮询兜底）。", "info")

        val start = System.currentTimeMillis()
        val poll = object : Runnable {
            override fun run() {
                if (pendingCallback == null) return
                if (usbManager.hasPermission(device)) {
                    val c = pendingCallback
                    pendingCallback = null
                    logLine("权限轮询确认：已授予。", "ok")
                    c?.invoke(true)
                    return
                }
                if (System.currentTimeMillis() - start > PERMISSION_TIMEOUT_MS) {
                    val c = pendingCallback
                    pendingCallback = null
                    logLine("权限超时（20s）：系统既没弹窗也没授权。检查是否点了「拒绝」或系统拦截了 USB 权限。", "err")
                    c?.invoke(false)
                    return
                }
                mainHandler.postDelayed(this, PERMISSION_POLL_MS)
            }
        }
        mainHandler.postDelayed(poll, PERMISSION_POLL_MS)
    }

    // ---- 阶段1：服务模式 (04DA:2370) ----

    private fun openServiceSession(onReady: (ServiceModeSession) -> Unit) {
        val device = findDevice(S9Config.USB_VID, S9Config.USB_PID)
        if (device == null) {
            val r = UsbDiag.scan(usbManager)
            ui { tvDiag.text = r.text }
            logLine("未发现 04DA:2370。当前总线 ${r.deviceCount} 个设备，${r.linkSpeed}。", "err")
            if (r.deviceCount == 0) {
                logLine("→ 手机侧没枚举到任何设备：先查 OTG 开关 / 换 OTG 转接头 / 换数据线。", "err")
            } else if (r.serialFound) {
                logLine("→ 只看到 04DA:FFFE：相机已在串口模式，请直接走「阶段 2」。", "warn")
            } else {
                logLine("→ 看到了其它设备但无 2370：可能相机没进服务模式，或 PID 不同（看上方诊断列表）。", "warn")
            }
            return
        }
        requestPermission(device) { granted ->
            if (!granted) { logLine("USB 权限被拒绝。", "err"); return@requestPermission }
            runTask("打开服务模式") {
                val session = ServiceModeSession.open(usbManager, device)
                try {
                    onReady(session)
                } finally {
                    session.close()
                }
            }
        }
    }

    private fun doProbe() = openServiceSession { session ->
        logLine("已连接服务模式，开始探测…", "info")
        val p = session.probe()
        val modelOk = p.modelId == ServiceModeSession.SERVICE_MODEL_ID
        logLine("服务模式 modelId=${p.modelId}", if (modelOk) "ok" else "warn")
        logLine("当前 9340 word = ${p.wLive}（0=关闭，1=已开启）", "info")
        logLine("cfg10=${p.w10} cfg11=${p.w11} · a3=${p.a3Ascii}", "info")
        ui { tvUsbState.text = "服务模式：${p.modelId} · 9340=${p.wLive}" }
    }

    private fun doEnable9340(enable: Boolean) = openServiceSession { session ->
        val target = if (enable) 1 else 0
        logLine("下发纯 RAM 指令 9340 <- $target …", "info")
        val msg = session.setSelector(target) { m, k -> logLine(m, k) }
        logLine(msg, "ok")
        ui { tvUsbState.text = "服务模式：9340=$target 已下发" }
    }

    // ---- 阶段2：串口模式 (04DA:FFFE) ----

    private fun doSerialConnect() {
        val device = findDevice(S9Config.USB_VID, S9Config.USB_PID_SERIAL)
        if (device == null) {
            val r = UsbDiag.scan(usbManager)
            ui { tvDiag.text = r.text }
            logLine("未发现 04DA:FFFE。", "err")
            if (r.serviceFound) logLine("→ 相机还在 2370 服务模式：先完成阶段 1，再拔插并切到串口模式。", "warn")
            return
        }
        requestPermission(device) { granted ->
            if (!granted) { logLine("USB 权限被拒绝。", "err"); return@requestPermission }
            runTask("连接串口") {
                try { serial?.close() } catch (_: Throwable) {}
                val s = CdcAcmSerial(usbManager, device)
                s.open()
                val c = ProResConsole(s)
                val ver = c.identity()
                serial = s
                console = c
                logLine("串口已连接，身份核验通过。", "ok")
                logLine("version: ${ver.trim().take(120)}", "info")
                ui { tvSerialState.text = "串口：已连接" }
            }
        }
    }

    private fun requireConsole(onReady: (ProResConsole) -> Unit) {
        val c = console
        if (c == null || serial?.isOpen != true) {
            logLine("串口尚未连接，请先点「连接串口 / 核验身份」。", "err")
            return
        }
        onReady(c)
    }

    private fun doInstall() {
        val level = selectedLevel()
        val enable4k = cbEnable4k.isChecked
        requireConsole { c -> runTask("安装") { c.install(level, enable4k) { m, k -> logLine(m, k) } } }
    }

    private fun doSwitch() {
        val level = selectedLevel()
        val enable4k = cbEnable4k.isChecked
        requireConsole { c -> runTask("切换策略") { c.mode(level, enable4k) { m, k -> logLine(m, k) } } }
    }

    private fun doStatus() = requireConsole { c -> runTask("状态") { c.status { m, k -> logLine(m, k) } } }

    private fun doUninstall() = requireConsole { c -> runTask("还原") { c.uninstall { m, k -> logLine(m, k) } } }
}

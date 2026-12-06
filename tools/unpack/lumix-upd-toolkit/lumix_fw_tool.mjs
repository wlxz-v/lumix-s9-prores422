#!/usr/bin/env node
/**
 * lumix_fw_tool.mjs — Backward-compatible CLI shim for open-camera-firmware.mjs
 */
import { main } from './open-camera-firmware.mjs';

main(process.argv);

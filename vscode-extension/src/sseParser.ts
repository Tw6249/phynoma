export interface SseFrame {
  event: string;
  data: string;
}

/**
 * 增量式 SSE（Server-Sent Events）帧解析器。
 * 兼容 \r\n 与 \n、任意分片边界、注释保活行（: keepalive）以及多行 data 字段。
 */
export class SseParser {
  private buffer = "";
  private eventName = "message";
  private dataLines: string[] = [];

  constructor(private readonly onFrame: (frame: SseFrame) => void) {}

  feed(chunk: string): void {
    this.buffer += chunk.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    let idx = this.buffer.indexOf("\n");
    while (idx !== -1) {
      const line = this.buffer.slice(0, idx);
      this.buffer = this.buffer.slice(idx + 1);
      this.processLine(line);
      idx = this.buffer.indexOf("\n");
    }
  }

  flush(): void {
    if (this.buffer.length > 0) {
      this.processLine(this.buffer);
      this.buffer = "";
    }
    this.dispatchIfPending();
  }

  private processLine(line: string): void {
    if (line === "") {
      this.dispatchIfPending();
      return;
    }
    if (line.startsWith(":")) {
      return;
    }
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);

    if (field === "event") {
      this.eventName = value || "message";
    } else if (field === "data") {
      this.dataLines.push(value);
    }
  }

  private dispatchIfPending(): void {
    if (this.dataLines.length === 0) {
      this.eventName = "message";
      return;
    }
    const frame: SseFrame = {
      event: this.eventName || "message",
      data: this.dataLines.join("\n"),
    };
    this.eventName = "message";
    this.dataLines = [];
    this.onFrame(frame);
  }
}

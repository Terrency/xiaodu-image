// XDH-01-A1 小度音箱 LLM 对话客户端（三阶段语音 + 文本 + 全模态）
// 纯 Go 标准库实现，零外部依赖。
//
// 模式 A（三阶段语音，默认完整链路）:
//   -voice        -> tinycap 录音 -> Whisper STT -> Chat -> TTS(wav) -> tinyplay 播放
// 模式 B（文本输入 -> 语音回答）:
//   -text "问题"  -> Chat -> TTS(wav) -> tinyplay 播放
// 模式 C（全模态，账号池恢复后可用）:
//   -omni         -> tinycap 录音 -> grok-voice-latest(audio in/out) -> tinyplay 播放
package main

import (
	"bufio"
	"bytes"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"mime/multipart"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"time"
)

const version = "2.2-voice"

type Config struct {
	APIKey      string `json:"api_key"`
	BaseURL     string `json:"base_url"`
	STTModel    string `json:"stt_model"`
	ChatModel   string `json:"chat_model"`
	TTSModel    string `json:"tts_model"`
	TTSVoice    string `json:"tts_voice"`
	OmniModel   string `json:"omni_model"`
	InputFormat string `json:"input_format"`
	RecordRate  int    `json:"record_rate"`
	RecordSecs  int    `json:"record_secs"`
	Prompt      string `json:"prompt"`
	OutputRate  int    `json:"output_rate"`
	MaxTokens   int    `json:"max_tokens"`
	Verbose     bool   `json:"verbose"`
}

// envOr 读取环境变量，为空时回退到默认值。
// 服务地址等私有信息一律走环境变量或 llm_client.json，不硬编码进源码。
func envOr(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func defaultConfig() Config {
	return Config{
		// 服务地址不写死：优先级 llm_client.json > 环境变量 LLM_BASE_URL > 空
		BaseURL:     envOr("LLM_BASE_URL", ""),
		STTModel:    "whisper-1",
		ChatModel:   "qwen3-coder-30b",
		TTSModel:    "tts-1",
		TTSVoice:    "alloy",
		OmniModel:   "grok-voice-latest",
		InputFormat: "wav",
		RecordRate:  16000,
		RecordSecs:  5,
		OutputRate:  24000,
		MaxTokens:   200,
		Prompt:      "你是一个友好、简洁的智能音箱助手。请用简短的中文口语回答，不要超过三句话。",
		Verbose:     true,
	}
}

func loadConfig(path string) Config {
	cfg := defaultConfig()
	b, err := os.ReadFile(path)
	if err != nil {
		return cfg
	}
	if err := json.Unmarshal(b, &cfg); err != nil {
		log.Printf("配置文件解析失败(%v)，使用默认配置", err)
		return cfg
	}
	d := defaultConfig()
	if cfg.BaseURL == "" {
		cfg.BaseURL = d.BaseURL
	}
	if cfg.STTModel == "" {
		cfg.STTModel = d.STTModel
	}
	if cfg.ChatModel == "" {
		cfg.ChatModel = d.ChatModel
	}
	if cfg.TTSModel == "" {
		cfg.TTSModel = d.TTSModel
	}
	if cfg.TTSVoice == "" {
		cfg.TTSVoice = d.TTSVoice
	}
	if cfg.OmniModel == "" {
		cfg.OmniModel = d.OmniModel
	}
	if cfg.InputFormat == "" {
		cfg.InputFormat = d.InputFormat
	}
	if cfg.RecordRate == 0 {
		cfg.RecordRate = d.RecordRate
	}
	if cfg.RecordSecs == 0 {
		cfg.RecordSecs = d.RecordSecs
	}
	if cfg.OutputRate == 0 {
		cfg.OutputRate = d.OutputRate
	}
	if cfg.MaxTokens == 0 {
		cfg.MaxTokens = d.MaxTokens
	}
	if cfg.Prompt == "" {
		cfg.Prompt = d.Prompt
	}
	cfg.BaseURL = strings.TrimRight(cfg.BaseURL, "/")
	return cfg
}

func (c Config) logf(format string, args ...interface{}) {
	if c.Verbose {
		log.Printf(format, args...)
	}
}

// ---------- 音频录制/播放 ----------

func record(cfg Config, path string) error {
	// 注意：tinycap 限时参数是小写 -t（不是大写 -T）
	args := []string{path, "-D", "0", "-d", "0", "-c", "1",
		"-r", fmt.Sprintf("%d", cfg.RecordRate),
		"-b", "16", "-t", fmt.Sprintf("%d", cfg.RecordSecs)}
	cmd := exec.Command("/usr/bin/tinycap", args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cfg.logf("录音: tinycap %s (%dHz mono %ds)", path, cfg.RecordRate, cfg.RecordSecs)
	// 兜底：即使 -t 失效，也在 secs+3 秒后强制 kill，避免永久卡死
	done := make(chan error, 1)
	go func() { done <- cmd.Run() }()
	select {
	case err := <-done:
		return err
	case <-time.After(time.Duration(cfg.RecordSecs+3) * time.Second):
		cfg.logf("录音超时，强制终止 tinycap")
		if cmd.Process != nil {
			cmd.Process.Kill()
		}
		<-done
		return nil
	}
}

func play(cfg Config, path string) error {
	cmd := exec.Command("/usr/bin/tinyplay", path, "-D", "0", "-d", "0")
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cfg.logf("播放: tinyplay %s", path)
	return cmd.Run()
}

// ---------- HTTP 工具 ----------

func postJSON(cfg Config, path string, payload interface{}) ([]byte, int, error) {
	b, _ := json.Marshal(payload)
	req, err := http.NewRequest("POST", cfg.BaseURL+path, bytes.NewReader(b))
	if err != nil {
		return nil, 0, err
	}
	req.Header.Set("Authorization", "Bearer "+cfg.APIKey)
	req.Header.Set("Content-Type", "application/json")
	client := &http.Client{Timeout: 120 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return nil, 0, err
	}
	defer resp.Body.Close()
	rb, _ := io.ReadAll(resp.Body)
	return rb, resp.StatusCode, nil
}

// ---------- 模式 A: Chat + TTS ----------

func chatText(cfg Config, userText string) (string, error) {
	payload := map[string]interface{}{
		"model": cfg.ChatModel,
		"messages": []map[string]string{
			{"role": "system", "content": cfg.Prompt},
			{"role": "user", "content": userText},
		},
		"max_tokens": cfg.MaxTokens,
	}
	rb, code, err := postJSON(cfg, "/chat/completions", payload)
	if err != nil {
		return "", err
	}
	if code != 200 {
		return "", fmt.Errorf("Chat HTTP %d: %s", code, string(rb))
	}
	var out struct {
		Choices []struct {
			Message struct {
				Content string `json:"content"`
			} `json:"message"`
		} `json:"choices"`
		Error *struct {
			Message string `json:"message"`
		} `json:"error"`
	}
	if err := json.Unmarshal(rb, &out); err != nil {
		return "", err
	}
	if out.Error != nil {
		return "", fmt.Errorf("Chat API: %s", out.Error.Message)
	}
	if len(out.Choices) == 0 {
		return "", fmt.Errorf("Chat 无返回: %s", string(rb))
	}
	return strings.TrimSpace(out.Choices[0].Message.Content), nil
}

func ttsWav(cfg Config, text string) ([]byte, error) {
	payload := map[string]interface{}{
		"model":           cfg.TTSModel,
		"voice":           cfg.TTSVoice,
		"input":           text,
		"response_format": "wav",
	}
	rb, code, err := postJSON(cfg, "/audio/speech", payload)
	if err != nil {
		return nil, err
	}
	if code != 200 {
		return nil, fmt.Errorf("TTS HTTP %d: %s", code, string(rb))
	}
	return rb, nil
}

func splitRound(cfg Config, userText string, workdir string, noAudio bool) error {
	fmt.Println("[1/2] LLM 思考...")
	reply, err := chatText(cfg, userText)
	if err != nil {
		return fmt.Errorf("Chat 失败: %v", err)
	}
	fmt.Printf("  助手: %s\n", reply)
	if reply == "" {
		return fmt.Errorf("助手回复为空")
	}
	fmt.Println("[2/2] 语音合成+播放...")
	audio, err := ttsWav(cfg, reply)
	if err != nil {
		return fmt.Errorf("TTS 失败: %v", err)
	}
	cfg.logf("TTS 音频 %d 字节, 头=%s", len(audio), audioHead(audio))
	outWav := workdir + "/out.wav"
	if err := os.WriteFile(outWav, audio, 0644); err != nil {
		return err
	}
	if noAudio {
		fmt.Printf("  [no-audio] 音频已保存到 %s (%d 字节)\n", outWav, len(audio))
		return nil
	}
	if err := play(cfg, outWav); err != nil {
		return fmt.Errorf("播放失败: %v", err)
	}
	return nil
}

// ---------- 模式 A: 三阶段语音（录音 -> Whisper STT -> Chat -> TTS） ----------

func sttWav(cfg Config, path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()

	var buf bytes.Buffer
	w := multipart.NewWriter(&buf)
	part, err := w.CreateFormFile("file", "in.wav")
	if err != nil {
		return "", err
	}
	if _, err := io.Copy(part, f); err != nil {
		return "", err
	}
	w.WriteField("model", cfg.STTModel)
	w.WriteField("language", "zh")
	w.Close()

	req, err := http.NewRequest("POST", cfg.BaseURL+"/audio/transcriptions", &buf)
	if err != nil {
		return "", err
	}
	req.Header.Set("Authorization", "Bearer "+cfg.APIKey)
	req.Header.Set("Content-Type", w.FormDataContentType())
	client := &http.Client{Timeout: 120 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	rb, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != 200 {
		return "", fmt.Errorf("STT HTTP %d: %s", resp.StatusCode, string(rb))
	}
	var out struct {
		Text string `json:"text"`
	}
	if err := json.Unmarshal(rb, &out); err != nil {
		return "", err
	}
	return strings.TrimSpace(out.Text), nil
}

func voiceRound(cfg Config, workdir string, noAudio bool) error {
	inWav := workdir + "/in.wav"
	fmt.Println("[1/3] 录音...")
	if err := record(cfg, inWav); err != nil {
		return fmt.Errorf("录音失败: %v", err)
	}
	fmt.Println("[2/3] 语音识别（Whisper）...")
	text, err := sttWav(cfg, inWav)
	if err != nil {
		return fmt.Errorf("STT 失败: %v", err)
	}
	if text == "" {
		return fmt.Errorf("未识别到语音内容")
	}
	fmt.Printf("  你说: %s\n", text)
	fmt.Println("[3/3] LLM 思考 + 语音合成...")
	return splitRound(cfg, text, workdir, noAudio)
}

func audioHead(b []byte) string {
	if len(b) >= 4 {
		return string(b[:4])
	}
	return ""
}

// ---------- 模式 B: 全模态 audio in/out ----------

func omniRound(cfg Config, workdir string) error {
	inWav := workdir + "/in.wav"
	outWav := workdir + "/out.wav"
	fmt.Println("[1/3] 录音...")
	if err := record(cfg, inWav); err != nil {
		return fmt.Errorf("录音失败: %v", err)
	}
	raw, err := os.ReadFile(inWav)
	if err != nil {
		return err
	}
	audioB64 := base64.StdEncoding.EncodeToString(raw)
	contentParts := []map[string]interface{}{
		{"type": "input_audio", "input_audio": map[string]string{
			"data": audioB64, "format": cfg.InputFormat}},
	}
	payload := map[string]interface{}{
		"model":      cfg.OmniModel,
		"modalities": []string{"text", "audio"},
		"audio":      map[string]interface{}{"voice": cfg.TTSVoice, "format": "wav"},
		"messages": []map[string]interface{}{
			{"role": "system", "content": cfg.Prompt},
			{"role": "user", "content": contentParts},
		},
	}
	fmt.Println("[2/3] 请求 grok-voice 全模态...")
	rb, code, err := postJSON(cfg, "/chat/completions", payload)
	if err != nil {
		return fmt.Errorf("全模态请求失败: %v", err)
	}
	if code != 200 {
		return fmt.Errorf("全模态 HTTP %d: %s", code, string(rb))
	}
	var out struct {
		Choices []struct {
			Message struct {
				Content string `json:"content"`
				Audio   *struct {
					Data       string `json:"data"`
					Transcript string `json:"transcript"`
				} `json:"audio"`
			} `json:"message"`
		} `json:"choices"`
		Error *struct {
			Message string `json:"message"`
		} `json:"error"`
	}
	if err := json.Unmarshal(rb, &out); err != nil {
		return fmt.Errorf("解析失败: %v", err)
	}
	if out.Error != nil {
		return fmt.Errorf("API: %s", out.Error.Message)
	}
	if len(out.Choices) == 0 {
		return fmt.Errorf("无 choices: %s", string(rb))
	}
	msg := out.Choices[0].Message
	if msg.Audio != nil {
		if msg.Audio.Transcript != "" {
			fmt.Printf("  你说: %s\n", msg.Audio.Transcript)
		}
		if msg.Content != "" {
			fmt.Printf("  助手: %s\n", msg.Content)
		}
		if msg.Audio.Data == "" {
			return fmt.Errorf("无音频返回")
		}
		data, err := base64.StdEncoding.DecodeString(msg.Audio.Data)
		if err != nil {
			return err
		}
		if len(data) >= 4 && string(data[:4]) == "RIFF" {
			os.WriteFile(outWav, data, 0644)
		} else {
			writeRawWav(data, outWav, cfg.OutputRate)
		}
		fmt.Println("[3/3] 播放...")
		return play(cfg, outWav)
	}
	// 无 audio 部分，退化为文本 + TTS
	fmt.Printf("  助手(文本): %s\n", msg.Content)
	return splitRound(cfg, msg.Content, workdir, false)
}

func writeRawWav(data []byte, path string, rate int) error {
	var buf bytes.Buffer
	buf.WriteString("RIFF")
	binary.Write(&buf, binary.LittleEndian, uint32(36+len(data)))
	buf.WriteString("WAVEfmt ")
	binary.Write(&buf, binary.LittleEndian, uint32(16))
	binary.Write(&buf, binary.LittleEndian, uint16(1))
	binary.Write(&buf, binary.LittleEndian, uint16(1))
	binary.Write(&buf, binary.LittleEndian, uint32(rate))
	binary.Write(&buf, binary.LittleEndian, uint32(rate*2))
	binary.Write(&buf, binary.LittleEndian, uint16(2))
	binary.Write(&buf, binary.LittleEndian, uint16(16))
	buf.WriteString("data")
	binary.Write(&buf, binary.LittleEndian, uint32(len(data)))
	buf.Write(data)
	return os.WriteFile(path, buf.Bytes(), 0644)
}

// ---------- 主流程 ----------

func main() {
	cfgPath := flag.String("c", "/opt/etc/llm_client.json", "配置文件路径")
	voiceMode := flag.Bool("voice", false, "三阶段语音：录音 -> Whisper STT -> Chat -> TTS 播放")
	textMode := flag.String("text", "", "文本对话：发送文本，LLM 回答后 TTS 播放")
	omniMode := flag.Bool("omni", false, "全模态模式：录音 -> grok-voice -> 播放（需 omnirouter 配置）")
	noAudio := flag.Bool("no-audio", false, "只处理不播放（调试用）")
	loop := flag.Bool("loop", false, "循环：从标准输入逐行读文本对话")
	showVer := flag.Bool("v", false, "显示版本")
	flag.Parse()

	if *showVer {
		fmt.Println("llm_client", version)
		return
	}
	cfg := loadConfig(*cfgPath)
	if cfg.APIKey == "" || strings.HasPrefix(cfg.APIKey, "sk-REPLACE") {
		log.Fatal("请先在配置文件中设置 api_key")
	}
	if cfg.BaseURL == "" {
		log.Fatal("未配置服务地址：请设置 llm_client.json 的 base_url，或导出环境变量 LLM_BASE_URL")
	}
	workdir := "/tmp/llm_client"
	os.MkdirAll(workdir, 0755)

	if *voiceMode {
		if err := voiceRound(cfg, workdir, *noAudio); err != nil {
			log.Fatalf("错误: %v", err)
		}
		return
	}

	if *omniMode {
		if err := omniRound(cfg, workdir); err != nil {
			log.Fatalf("错误: %v", err)
		}
		return
	}

	if *textMode != "" {
		if err := splitRound(cfg, *textMode, workdir, *noAudio); err != nil {
			log.Fatalf("错误: %v", err)
		}
		return
	}

	if *loop {
		fmt.Println("=== 文本对话循环（每行一个输入，Ctrl+C 退出）===")
		scanner := bufio.NewScanner(os.Stdin)
		for scanner.Scan() {
			line := strings.TrimSpace(scanner.Text())
			if line == "" {
				continue
			}
			if err := splitRound(cfg, line, workdir, *noAudio); err != nil {
				log.Printf("错误: %v", err)
			}
		}
		return
	}

	fmt.Println("用法: llm_client -voice [-no-audio] | -text '问题' | -omni | -loop | -v")
}

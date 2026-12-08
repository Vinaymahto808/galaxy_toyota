import { generateSimliSessionToken } from "simli-client";

const apiKey = process.env.SIMLI_API_KEY;
if (!apiKey) {
  process.stderr.write("SIMLI_API_KEY is missing\n");
  process.exit(1);
}

try {
  const { session_token, warnings } = await generateSimliSessionToken({
    apiKey,
    config: {
      faceId: process.env.SIMLI_FACE_ID || "14c60d62-6ebf-424d-b626-1f4f91c33b04",
      handleSilence: true,
      // 2026-12-01: a tab left open held one of the plan's few concurrent sessions for 5 min ("RATE LIMIT REACHED")
      maxSessionLength: 1200,
      maxIdleTime: 90,
      audioInputFormat: "pcm16",
      streaming_width: 768,
      streaming_height: 768,
      camera: { pos_x_off: -0.06, pos_y_off: -0.08 },
      background_id: process.env.SIMLI_BACKGROUND_ID || "31d73743-e3a8-4db6-b565-23f03c6aa788",
    },
  });
  process.stdout.write(JSON.stringify({ session_token, warnings }));
} catch (error) {
  const detail = typeof error === "string" ? error : error?.message || String(error);
  process.stderr.write(`${detail.slice(0, 500)}\n`);
  process.exit(1);
}

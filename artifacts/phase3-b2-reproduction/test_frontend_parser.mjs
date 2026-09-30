// test_frontend_parser.mjs
// Offline reproduction of Scenario D: Frontend SSE parser behavior on EOF without done event.
// Uses real streamLocalQuestion from frontend/src/services/api.js with a synthetic ReadableStream.

import { streamLocalQuestion } from '../../frontend/src/services/api.js';

function createMockResponse(chunks) {
  let index = 0;
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    pull(controller) {
      if (index < chunks.length) {
        controller.enqueue(encoder.encode(chunks[index]));
        index++;
      } else {
        controller.close();
      }
    }
  });

  return new Response(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' }
  });
}

async function testScenarioD1_MidFrameCutoff() {
  console.log('\n--- Scenario D1: Mid-Frame Cutoff (TCP drop mid-JSON) ---');
  const chunks = [
    'data: {"type": "stream_started", "request_id": "d1-req"}\n\n',
    'data: {"type": "meta", "kind": "general"}\n\n',
    'data: {"type": "chunk", "content": "شروع متن...', // Mid-frame cut, stream terminates here!
  ];

  globalThis.fetch = async () => createMockResponse(chunks);

  let startedCalled = false;
  let metaCalled = false;
  let chunkReceived = '';
  let doneCalled = false;

  await streamLocalQuestion('سؤال تستی', {}, {
    onStarted: () => { startedCalled = true; },
    onMeta: () => { metaCalled = true; },
    onChunk: (text) => { chunkReceived += text; },
    onDone: () => { doneCalled = true; },
  });

  console.log('  [OK] streamLocalQuestion completed without throwing unhandled exception');
  console.log(`  [OK] startedCalled: ${startedCalled}`);
  console.log(`  [OK] metaCalled: ${metaCalled}`);
  console.log(`  [OK] chunkReceived for incomplete frame: "${chunkReceived}" (correctly dropped, not corrupt)`);
  console.log(`  [OK] onDone was NOT called: ${!doneCalled} (done event never reached client)`);

  if (doneCalled) throw new Error('Assertion failed: onDone should not be called');
  if (chunkReceived !== '') throw new Error('Assertion failed: incomplete frame should not emit chunk');
}

async function testScenarioD2_CompleteFrameNoDone() {
  console.log('\n--- Scenario D2: Complete Chunk Frame Followed by EOF (No Done Event) ---');
  const chunks = [
    'data: {"type": "stream_started", "request_id": "d2-req"}\n\n',
    'data: {"type": "meta", "kind": "general"}\n\n',
    'data: {"type": "chunk", "content": "این یک متن نیمه‌کاره است که"}\n\n',
    // EOF here without {"type": "done"}
  ];

  globalThis.fetch = async () => createMockResponse(chunks);

  let startedCalled = false;
  let metaCalled = false;
  let chunkReceived = '';
  let doneCalled = false;

  await streamLocalQuestion('سؤال تستی ۲', {}, {
    onStarted: () => { startedCalled = true; },
    onMeta: () => { metaCalled = true; },
    onChunk: (text) => { chunkReceived += text; },
    onDone: () => { doneCalled = true; },
  });

  console.log('  [OK] streamLocalQuestion completed without throwing error');
  console.log(`  [OK] chunkReceived: "${chunkReceived}"`);
  console.log(`  [OK] onDone was NOT called: ${!doneCalled} (proves client never receives completion signal)`);

  if (doneCalled) throw new Error('Assertion failed: onDone should not be called on EOF without done event');
  if (chunkReceived !== 'این یک متن نیمه‌کاره است که') throw new Error('Assertion failed: chunk should be delivered');
}

async function main() {
  console.log('============================================================');
  console.log('Scenario D: Frontend Parser Reproduction (Node.js)');
  console.log('============================================================');
  try {
    await testScenarioD1_MidFrameCutoff();
    await testScenarioD2_CompleteFrameNoDone();
    console.log('\n============================================================');
    console.log('SCENARIO D TESTS PASSED (0 failures)');
    console.log('============================================================');
  } catch (err) {
    console.error('\nFAILED:', err);
    process.exit(1);
  }
}

main();

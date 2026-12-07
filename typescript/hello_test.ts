import { greeting } from "./greeting";

// Dependency-free test: an uncaught exception makes node exit non-zero,
// which Bazel reports as a test failure.
const expected = "Hello from TypeScript + Bazel!";
const actual = greeting();
if (actual !== expected) {
  throw new Error(`expected "${expected}", got "${actual}"`);
}
console.log("TypeScript hello_test passed");

#include <iostream>

#include "starlark/generated_greeting.h"

int main() {
  if (StarlarkGreeting() != "Hello from a custom Starlark rule + Bazel!") {
    std::cerr << "unexpected greeting: " << StarlarkGreeting() << std::endl;
    return 1;
  }
  std::cout << "Starlark demo_test passed" << std::endl;
  return 0;
}

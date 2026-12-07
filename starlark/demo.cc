#include <iostream>

#include "starlark/generated_greeting.h"  // generated at build time

int main() {
  std::cout << StarlarkGreeting() << std::endl;
  return 0;
}

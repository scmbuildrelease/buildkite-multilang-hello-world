// Intentional compile error for the failure-handling demo. Built only on request.
#include <string>

int main() {
  std::string greeting = 42;  // error: no viable conversion from int to std::string
  return greeting.size();
}

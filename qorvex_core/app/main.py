import sys
from qorvex_core.app.providers.manager import ProviderManager


def main():
    manager = ProviderManager()

    if len(sys.argv) < 2:
        print("Usage: python -m qorvex_core.app.main <prompt> [--provider deepseek]")
        return

    # Parse arguments
    args = sys.argv[1:]
    provider_name = "deepseek"  # default
    
    if "--provider" in args:
        idx = args.index("--provider")
        if idx + 1 < len(args):
            provider_name = args[idx + 1]
            args = args[:idx] + args[idx + 2:]
    
    prompt = " ".join(args)

    if not prompt:
        print("Please enter a message.")
        return

    print("================================")
    print("       QORVEX CORE")
    print("================================")

    print(f"\nQORVEX is consulting {provider_name}...\n")

    try:
        response = manager.generate(provider_name, prompt)

        print("QORVEX RESPONSE:\n")
        print(response)

    except (RuntimeError, ValueError) as error:
        print(f"\nQORVEX ERROR: {error}")


if __name__ == "__main__":
    main()

package main

import (
	"fmt"
	"os"
)

func main() {
	fmt.Println("staged")
	fmt.Fprintln(os.Stderr, "nothing is staged")
}

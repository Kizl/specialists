package ledger

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
)

type Entry struct {
	ID    string
	Cents int
}

// Append adds an entry to the file. It fails if the disk is full or the file can't be opened.
func Append(path string, e Entry) error {
	b, err := json.Marshal(e)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Write(append(b, '\n'))
	return err
}

func Settle(path string, entries []Entry) (int, error) {
	total := 0
	for _, e := range entries {
		if e.Cents == 0 {
			return 0, errors.New("empty entry")
		}
		if err := Append(path, e); err != nil {
			return 0, fmt.Errorf("settle %s: %w", e.ID, err)
		}
		total += e.Cents
	}
	return total, nil
}

func Limit(path string) int {
	b, err := os.ReadFile(path)
	if err != nil {
		return 1000
	}
	var limit struct{ Cents int }
	json.Unmarshal(b, &limit)
	return limit.Cents
}

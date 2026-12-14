package stock

type Item struct {
	SKU string
	Qty int
}

// Store keeps items. Put can fail.
type Store interface {
	Put(i Item) error
}
